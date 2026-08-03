# Evidence-First Roadmap Grounding Implementation Plan

> **For Codex:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Use superpowers:test-driven-development for every behavior change and superpowers:verification-before-completion before claiming success.

**Goal:** Generate textbook-only roadmaps whose nodes are derived from persisted evidence, and generate every lesson from the exact evidence anchors stored with its roadmap node.

**Architecture:** Add a subject-wide coverage pass that combines lexical matches with real dense cosine scores while the reranker remains disabled. Persist the immutable coverage manifest and node-to-chunk anchors atomically with the roadmap, constrain and validate planner output against those evidence groups, and make lesson generation start from the persisted anchors. Existing roadmaps remain readable and are migrated through an explicit, idempotent rebuild flow that creates a replacement version only after the new roadmap succeeds.

**Tech Stack:** Python 3.11+, FastAPI, SQLModel/SQLAlchemy, ChromaDB, Pydantic, pytest, React, TypeScript, Vite, pnpm.

---

## Non-negotiable invariants

- Only chunks with `is_official=true` and the requested subject may enter a coverage manifest.
- Unless the user explicitly selects a book or grade, discovery searches every indexed textbook for that subject.
- The disabled-reranker path preserves Chroma's real cosine-derived score; it never manufactures descending scores.
- Every generated node references one or more evidence-group IDs and one or more immutable source chunk IDs.
- A planner node that cannot be resolved to the manifest is rejected before persistence.
- Lesson retrieval starts with the node's persisted anchors. Secondary retrieval may add context but may not replace or remove anchors.
- GET endpoints remain read-only. Legacy migration happens only through `POST /roadmaps/{id}/rebuild`.
- Rebuild keeps the old roadmap intact and publishes the replacement only after the entire new roadmap transaction commits.
- Unsupported requests return an explicit domain error instead of a roadmap padded with unsupported steps.

## Error contract

| Code | HTTP | Meaning |
|---|---:|---|
| `TOPIC_NOT_COVERED_BY_TEXTBOOKS` | 422 | No official evidence group supports the requested topic. |
| `ROADMAP_HAS_NO_SUPPORTED_NODES` | 422 | Planner output was fully rejected by manifest validation. |
| `ROADMAP_SOURCE_UNAVAILABLE` | 409 | A persisted anchor can no longer be resolved from the immutable snapshot/index. |
| `ROADMAP_REBUILD_IN_PROGRESS` | 409 | Another rebuild owns the legacy roadmap migration. |
| `LESSON_GENERATION_FAILED` | 502 | The model failed despite valid anchored context; no empty lesson is saved. |

## Task 1: Make dense-only ranking honest and expose indexed payload access

**Files:**

- Modify: `ai/rag/clients.py`
- Modify: `ai/index/vector_store.py`
- Modify: `backend/app/config.py`
- Modify: `backend/app/services/roadmap_rag_context_service.py`
- Create: `backend/tests/test_roadmap_dense_only.py`

**Step 1: Write failing tests for effective reranker state and score preservation**

Create a fake vector store that returns candidates in the wrong list order but with real scores `0.21` and `0.82`. Assert that the disabled-reranker path returns `0.82` first and retains both original scores. Also assert that `rerank()` is never called when either the backend flag is false or `ai.rag.clients.reranker_available()` is false.

```python
def test_disabled_reranker_preserves_dense_scores(monkeypatch):
    store = FakeStore(scores=[0.21, 0.82])
    monkeypatch.setattr(clients, "reranker_available", lambda: False)
    monkeypatch.setattr(clients, "rerank", Mock(side_effect=AssertionError("must not run")))

    service = RoadmapRagContextService(store=store)
    context = service.build_context(node=benzene_node(), subject="شیمی")

    assert [item["score"] for item in context["chunks"]] == [0.82, 0.21]
```

Add a vector-store unit test that stubs `collection.get()` and verifies `get_payloads(ids=..., where=...)` reconstructs the same payload shape returned by `query()`.

**Step 2: Run the new test and confirm it fails**

Run:

```bash
rtk venv/bin/python -m pytest backend/tests/test_roadmap_dense_only.py -q
```

Expected: failure because effective reranker availability and `get_payloads()` do not exist.

**Step 3: Implement the smallest ranking and payload APIs**

In `ai/rag/clients.py`, expose the actual runtime state without changing the generic reranker response shape:

```python
def reranker_available() -> bool:
    return not RERANK_DISABLED
```

In `backend/app/config.py`, keep the reranker off by default:

```python
ROADMAP_ENABLE_RERANKER: bool = False
ROADMAP_EVIDENCE_FIRST_ENABLED: bool = True
```

In `RoadmapRagContextService`, calculate one effective flag and skip `rerank()` unless both switches are enabled:

```python
use_reranker = settings.ROADMAP_ENABLE_RERANKER and reranker_available()
if use_reranker:
    ranked = rerank(query, candidates, top_n=len(candidates))
else:
    ranked = sorted(candidates, key=lambda item: float(item.get("score", 0.0)), reverse=True)
```

Add this public method to `ChromaStore`:

```python
def get_payloads(
    self,
    ids: list[str] | None = None,
    where: dict | None = None,
) -> list[dict]:
    result = self.col.get(
        ids=ids,
        where=where,
        include=["documents", "metadatas"],
    )
    return [
        {"id": chunk_id, "text": document or "", **(metadata or {})}
        for chunk_id, document, metadata in zip(
            result.get("ids", []),
            result.get("documents", []),
            result.get("metadatas", []),
        )
    ]
```

Do not use the generic disabled `rerank()` fallback anywhere in roadmap coverage or lesson retrieval.

**Step 4: Run focused and regression tests**

```bash
rtk venv/bin/python -m pytest backend/tests/test_roadmap_dense_only.py backend/tests/test_multibook.py -q
```

Expected: PASS.

**Step 5: Commit**

```bash
rtk git add ai/rag/clients.py ai/index/vector_store.py backend/app/config.py backend/app/services/roadmap_rag_context_service.py backend/tests/test_roadmap_dense_only.py
rtk git commit -m "fix: preserve dense scores without reranking"
```

## Task 2: Build an official, cross-book coverage manifest

**Files:**

- Create: `backend/app/schemas/roadmap_coverage.py`
- Create: `backend/app/services/roadmap_coverage_service.py`
- Create: `backend/tests/test_roadmap_coverage.py`
- Modify: `backend/app/config.py`

**Step 1: Write coverage behavior tests**

Use an in-memory fake store with these fixture chunks:

- Chemistry 2: a direct benzene definition containing `بنزن`.
- Chemistry 3: a supported benzene use/property passage.
- Chemistry 3: an unrelated organic chemistry passage with an artificially high dense score.
- A non-official benzene note.
- A physics chunk containing the word benzene.

Test that:

1. `discover("بنزن را کامل توضیح بده", subject="شیمی")` searches all chemistry books when no book is selected.
2. The manifest contains the direct Chemistry 2 and relevant Chemistry 3 anchors.
3. Non-official, wrong-subject, and unsupported anchors are excluded.
4. A request for Hückel with no textbook occurrence raises `TOPIC_NOT_COVERED_BY_TEXTBOOKS`.
5. Repeated discovery over identical input yields stable anchor and evidence-group IDs.
6. Supplying `selected_book_id` narrows discovery only when explicitly provided.

```python
def test_benzene_discovery_is_cross_book_and_official_only():
    manifest = service.discover(
        user_request="بنزن را از پایه و کامل توضیح بده",
        subject="شیمی",
    )
    assert {anchor.book_id for anchor in manifest.anchors} == {"chemistry-2", "chemistry-3"}
    assert all(anchor.is_official for anchor in manifest.anchors)
    assert all(anchor.subject == "شیمی" for anchor in manifest.anchors)
```

**Step 2: Run tests and confirm failure**

```bash
rtk venv/bin/python -m pytest backend/tests/test_roadmap_coverage.py -q
```

Expected: import failure because the schema and service are absent.

**Step 3: Define immutable manifest schemas**

Implement strict Pydantic models:

```python
class SourceAnchor(BaseModel):
    chunk_id: str
    content_hash: str
    text: str
    subject: str
    book_id: str
    book: str
    grade: str | None = None
    chapter: str | None = None
    section_title: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    chunk_type: str | None = None
    is_official: bool = True
    dense_score: float = 0.0
    lexical_score: float = 0.0

class EvidenceGroup(BaseModel):
    id: str
    canonical_topic: str
    book_id: str
    book: str
    grade: str | None = None
    chapter: str | None = None
    chunk_ids: list[str]
    coverage_score: float
    coverage_status: Literal["supported", "partial"]

class CoverageManifest(BaseModel):
    version: int = 1
    subject: str
    requested_topic: str
    retrieval_method: str = "lexical+dense(cosine)"
    anchors: list[SourceAnchor]
    evidence_groups: list[EvidenceGroup]
```

**Step 4: Implement deterministic lexical+dense discovery**

`RoadmapCoverageService.discover()` must:

1. Normalize Persian/Arabic character variants and whitespace.
2. Derive query terms deterministically; do not ask an LLM to invent related concepts.
3. Fetch official subject payloads using `get_payloads(where=...)` for lexical scoring.
4. Run the existing embedder and `store.query()` for dense candidates with the same official subject filter.
5. Merge candidates by chunk ID, retaining real dense scores.
6. Require at least one lexical topic hit for a group to be `supported`; dense-only candidates may enrich an already lexically anchored group but cannot establish an unsupported topic by themselves.
7. Group by canonical `(book_id, chapter, section_title)` and generate stable SHA-256 IDs from normalized group keys and sorted chunk IDs.
8. Preserve an indexed `content_hash` when present; otherwise derive it deterministically from normalized source text and stable metadata.
9. Sort anchors and groups deterministically before returning the manifest.

Add explicit configuration values:

```python
ROADMAP_COVERAGE_DENSE_TOP_K: int = 40
ROADMAP_COVERAGE_DENSE_MIN_SCORE: float = 0.45
ROADMAP_COVERAGE_LEXICAL_MIN_SCORE: float = 0.20
ROADMAP_COVERAGE_MAX_ANCHORS: int = 30
```

Raise the existing application error type with code `TOPIC_NOT_COVERED_BY_TEXTBOOKS` if there are no supported groups.

**Step 5: Run tests**

```bash
rtk venv/bin/python -m pytest backend/tests/test_roadmap_coverage.py -q
```

Expected: PASS.

**Step 6: Commit**

```bash
rtk git add backend/app/schemas/roadmap_coverage.py backend/app/services/roadmap_coverage_service.py backend/app/config.py backend/tests/test_roadmap_coverage.py
rtk git commit -m "feat: discover textbook roadmap coverage"
```

## Task 3: Persist coverage and node anchors atomically

**Files:**

- Modify: `backend/app/models/roadmaps.py`
- Modify: `backend/app/repositories/roadmap_repository.py`
- Modify: `backend/app/schemas/roadmaps.py`
- Modify: `backend/app/database.py`
- Modify: `backend/tests/test_db_migrate.py`
- Create: `backend/tests/test_roadmap_evidence_repository.py`

**Step 1: Write failing persistence tests**

Test both a fresh SQLite database and an existing database that lacks the new columns. Assert that:

- `roadmap_coverage_snapshots` and `roadmap_replacements` tables exist.
- old `roadmap_nodes` gain all evidence columns without data loss.
- `create_evidence_roadmap()` persists roadmap, coverage snapshot, nodes, and anchors in one commit.
- an exception while inserting the last node rolls back the roadmap and snapshot.
- manifest JSON round-trips exactly and is not recomputed during reads.

**Step 2: Run tests and confirm failure**

```bash
rtk venv/bin/python -m pytest backend/tests/test_db_migrate.py backend/tests/test_roadmap_evidence_repository.py -q
```

Expected: missing models, columns, and repository method.

**Step 3: Add storage models**

Add these node fields with migration-safe defaults:

```python
canonical_topic: str = Field(default="")
evidence_group_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
source_chunk_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
source_scope: dict = Field(default_factory=dict, sa_column=Column(JSON))
coverage_score: float = Field(default=0.0)
coverage_status: str | None = Field(default=None, index=True)
coverage_version: int = Field(default=0, index=True)
```

Add:

```python
class RoadmapCoverageSnapshot(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    roadmap_id: str = Field(foreign_key="roadmaps.id", unique=True, index=True)
    subject: str = Field(index=True)
    requested_topic: str
    manifest_json: dict = Field(sa_column=Column(JSON))
    retrieval_method: str
    coverage_version: int = Field(default=1)
    created_at: datetime = Field(default_factory=utc_now)

class RoadmapReplacement(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    legacy_roadmap_id: str = Field(foreign_key="roadmaps.id", unique=True, index=True)
    replacement_roadmap_id: str | None = Field(default=None, foreign_key="roadmaps.id", index=True)
    status: str = Field(default="pending", index=True)
    error_code: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
```

Extend the existing SQLite additive migration helper to create tables and add node columns idempotently.

**Step 4: Add one atomic repository boundary**

Implement:

```python
def create_evidence_roadmap(
    self,
    request: RoadmapGenerateRequest,
    structure: dict,
    manifest: CoverageManifest,
    replacement: RoadmapReplacement | None = None,
) -> Roadmap:
    ...
```

This method must use `flush()` while assembling records and call `commit()` exactly once. It maps each validated node's evidence groups to source chunk IDs and derives `source_scope` from manifest metadata, never from planner-provided book filters. On failure, call `rollback()` and re-raise.

Add read methods for coverage snapshot and replacement state. Expose evidence fields in response schemas plus:

```python
needs_rebuild: bool = False
replacement_roadmap_id: str | None = None
```

A roadmap needs rebuild when it has nodes but no coverage snapshot/version-1 anchors.

**Step 5: Run tests**

```bash
rtk venv/bin/python -m pytest backend/tests/test_db_migrate.py backend/tests/test_roadmap_evidence_repository.py -q
```

Expected: PASS.

**Step 6: Commit**

```bash
rtk git add backend/app/models/roadmaps.py backend/app/repositories/roadmap_repository.py backend/app/schemas/roadmaps.py backend/app/database.py backend/tests/test_db_migrate.py backend/tests/test_roadmap_evidence_repository.py
rtk git commit -m "feat: persist roadmap evidence anchors"
```

## Task 4: Bind planning to evidence groups and reject hallucinated nodes

**Files:**

- Modify: `ai/rag/roadmap_planner.py`
- Create: `backend/app/services/evidence_first_roadmap_service.py`
- Create: `backend/tests/test_evidence_first_roadmap_service.py`
- Modify: `backend/tests/test_roadmaps.py`

**Step 1: Write failing orchestration tests**

Mock the planner to return:

- one node referencing a valid benzene definition evidence group;
- one node referencing a valid textbook property group;
- one Hückel node with an unknown evidence-group ID;
- one nitration node with no evidence IDs.

Assert the service persists only the two supported nodes, keeps their original sequence after compaction, and never pads the roadmap to a minimum node count. Assert that an all-invalid planner response raises `ROADMAP_HAS_NO_SUPPORTED_NODES` and writes nothing.

Also test all three planner entry points: structure, full generation, and streaming generation.

**Step 2: Run tests and confirm failure**

```bash
rtk venv/bin/python -m pytest backend/tests/test_evidence_first_roadmap_service.py backend/tests/test_roadmaps.py -q
```

Expected: service missing and planner signatures reject the manifest.

**Step 3: Add evidence-bound planner input**

Add optional `coverage_manifest` arguments to:

```python
plan_roadmap_structure(..., coverage_manifest: dict | None = None)
plan_roadmap(..., coverage_manifest: dict | None = None)
plan_roadmap_stream(..., coverage_manifest: dict | None = None)
```

When present, render a compact manifest containing evidence-group IDs, canonical topics, books, grades, chapters, and short grounded excerpts. The prompt must state:

- produce nodes only from supplied evidence groups;
- include `evidence_group_ids` on every node;
- do not invent `book_filters` or `grade_filters`;
- do not add prerequisite, enrichment, or minimum-count nodes unless evidence supports them;
- a short roadmap is correct when the book has limited coverage.

Keep the old prompt only for the feature-flag rollback path.

**Step 4: Implement post-planner validation and orchestration**

`EvidenceFirstRoadmapService` should have one internal flow used by all API modes:

```python
def create(self, request: RoadmapGenerateRequest, mode: Literal["structure", "full"]) -> Roadmap:
    manifest = self.coverage.discover(...)
    planned = self.planner(..., coverage_manifest=manifest.model_dump())
    validated = self.validate_structure(planned, manifest)
    return self.repository.create_evidence_roadmap(request, validated, manifest)
```

Validation must:

1. reject unknown or absent group IDs;
2. resolve anchors exclusively from the manifest;
3. derive title/canonical topic from evidence when planner text is blank or broader than the evidence;
4. merge duplicate nodes that resolve to the same evidence groups;
5. recompute contiguous sequence numbers;
6. reject the entire creation if no nodes remain.

For streaming, coverage and validation happen before emitting the final persisted roadmap ID. It is acceptable to stream progress events, but never emit an unvalidated node as saved.

**Step 5: Run tests**

```bash
rtk venv/bin/python -m pytest backend/tests/test_evidence_first_roadmap_service.py backend/tests/test_roadmaps.py -q
```

Expected: PASS.

**Step 6: Commit**

```bash
rtk git add ai/rag/roadmap_planner.py backend/app/services/evidence_first_roadmap_service.py backend/tests/test_evidence_first_roadmap_service.py backend/tests/test_roadmaps.py
rtk git commit -m "feat: bind roadmap planning to textbook evidence"
```

## Task 5: Route every roadmap creation path through evidence-first planning

**Files:**

- Modify: `backend/app/api/routes/roadmaps.py`
- Modify: `backend/app/services/roadmap_suggestion_service.py`
- Create: `backend/tests/test_evidence_roadmap_api.py`
- Modify: `backend/tests/test_tutor_roadmap_suggestion.py`

**Step 1: Write API integration tests**

Cover:

- `POST /roadmaps/generate/structure`
- `POST /roadmaps/generate`
- streaming generation
- tutor-triggered roadmap creation

For each path, assert that coverage discovery receives `subject="شیمی"` with no implicit book pin, and that the returned nodes include persisted source chunk IDs. Verify an explicit book selection is forwarded. Verify unsupported topics return the error contract and create no rows.

**Step 2: Run tests and confirm failure**

```bash
rtk venv/bin/python -m pytest backend/tests/test_evidence_roadmap_api.py backend/tests/test_tutor_roadmap_suggestion.py -q
```

Expected: existing routes bypass the new service and tutor scope pins the first book.

**Step 3: Wire the service into dependencies and routes**

When `ROADMAP_EVIDENCE_FIRST_ENABLED` is true, every creation endpoint delegates to `EvidenceFirstRoadmapService`. Keep the old path in one explicit `else` branch as a temporary kill switch. Do not duplicate coverage or validation logic in route handlers.

Update tutor roadmap creation to use the same service. Remove the behavior that selects the first configured book for a subject; pass only subject unless the user explicitly selected a book or grade.

Add structured logs without source text:

```python
logger.info(
    "roadmap_coverage_discovered",
    extra={"subject": subject, "anchor_count": len(manifest.anchors), "group_count": len(manifest.evidence_groups)},
)
logger.info(
    "roadmap_nodes_validated",
    extra={"accepted": accepted_count, "rejected": rejected_count},
)
```

**Step 4: Run focused route tests**

```bash
rtk venv/bin/python -m pytest backend/tests/test_evidence_roadmap_api.py backend/tests/test_tutor_roadmap_suggestion.py backend/tests/test_roadmaps.py -q
```

Expected: PASS.

**Step 5: Commit**

```bash
rtk git add backend/app/api/routes/roadmaps.py backend/app/services/roadmap_suggestion_service.py backend/tests/test_evidence_roadmap_api.py backend/tests/test_tutor_roadmap_suggestion.py
rtk git commit -m "feat: use evidence-first roadmap generation"
```

## Task 6: Generate lessons from immutable node anchors

**Files:**

- Create: `backend/app/services/anchored_lesson_context_service.py`
- Modify: `backend/app/services/roadmap_lesson_service.py`
- Modify: `backend/app/repositories/roadmap_repository.py`
- Create: `backend/tests/test_anchored_lesson_context.py`
- Create: `backend/tests/test_roadmap_lesson_service.py`

**Step 1: Write failing lesson tests**

Test that:

1. the first context chunks exactly match `node.source_chunk_ids` in manifest order;
2. secondary dense retrieval can append a relevant official chunk but cannot reorder or remove anchors;
3. unrelated high-scoring chunks from another subject/book are excluded;
4. a missing anchor returns `ROADMAP_SOURCE_UNAVAILABLE` and saves no lesson;
5. model output `not_enough_rag_context` despite valid anchors returns `LESSON_GENERATION_FAILED` and saves no placeholder lesson;
6. retrying a successfully generated node returns the stored lesson without another model call.

**Step 2: Run tests and confirm failure**

```bash
rtk venv/bin/python -m pytest backend/tests/test_anchored_lesson_context.py backend/tests/test_roadmap_lesson_service.py -q
```

Expected: lesson service performs fresh unanchored retrieval.

**Step 3: Implement anchored context construction**

`AnchoredLessonContextService.build()` must load the roadmap's persisted `CoverageManifest`, resolve every node source ID, and return anchors first:

```python
anchor_by_id = {anchor.chunk_id: anchor for anchor in manifest.anchors}
anchors = [anchor_by_id[chunk_id] for chunk_id in node.source_chunk_ids]
if len(anchors) != len(node.source_chunk_ids):
    raise APIError(409, "ROADMAP_SOURCE_UNAVAILABLE", ...)

secondary = self.retrieve_secondary(node, anchors)
return {
    "chunks": [to_context(a, anchored=True) for a in anchors]
        + [to_context(c, anchored=False) for c in secondary],
    "source_scope": node.source_scope,
    "coverage_version": node.coverage_version,
}
```

Secondary retrieval must use the node's server-derived subject/book scope and deduplicate by chunk ID. It remains lexical+dense with the reranker off.

**Step 4: Switch version-1 nodes to the anchored path**

In `RoadmapLessonService`, use anchored context when `coverage_version == 1`. Keep the legacy path only for legacy nodes that have not yet been rebuilt. Never silently downgrade a version-1 node to unanchored retrieval.

Persist a `RagContextSnapshot` containing the exact anchor IDs, appended chunk IDs, score provenance, and coverage version. Save the lesson and RAG snapshot in one transaction.

**Step 5: Run tests**

```bash
rtk venv/bin/python -m pytest backend/tests/test_anchored_lesson_context.py backend/tests/test_roadmap_lesson_service.py -q
```

Expected: PASS.

**Step 6: Commit**

```bash
rtk git add backend/app/services/anchored_lesson_context_service.py backend/app/services/roadmap_lesson_service.py backend/app/repositories/roadmap_repository.py backend/tests/test_anchored_lesson_context.py backend/tests/test_roadmap_lesson_service.py
rtk git commit -m "feat: generate roadmap lessons from anchors"
```

## Task 7: Rebuild legacy roadmaps safely and guide the frontend to replacements

**Files:**

- Modify: `backend/app/api/routes/roadmaps.py`
- Modify: `backend/app/repositories/roadmap_repository.py`
- Create: `backend/tests/test_roadmap_rebuild.py`
- Modify: `front/curve/src/shared/api/roadmapApi.ts`
- Modify: `front/curve/src/shared/api/roadmapMappers.ts`
- Modify: `front/curve/src/pages/RoadmapDetail/RoadmapDetailPage.tsx`
- Modify: `front/curve/scripts/api-mapping-check.ts`

**Step 1: Write failing backend rebuild tests**

Assert:

- rebuilding a legacy roadmap creates a replacement with evidence anchors and leaves the legacy rows unchanged;
- a second POST returns the same completed replacement ID;
- concurrent/in-progress rebuild returns `ROADMAP_REBUILD_IN_PROGRESS`;
- failed generation records failure but does not assign `replacement_roadmap_id` or hide the old roadmap;
- attempting to rebuild an evidence-first roadmap returns its own ID without mutation;
- only the original owner can rebuild.

**Step 2: Run the backend test and confirm failure**

```bash
rtk venv/bin/python -m pytest backend/tests/test_roadmap_rebuild.py -q
```

Expected: endpoint absent.

**Step 3: Implement idempotent rebuild**

Add authenticated:

```text
POST /api/roadmaps/{roadmap_id}/rebuild
```

The route claims or reads a `RoadmapReplacement` record, reconstructs a generation request from the legacy roadmap's original subject/topic/difficulty, and invokes `EvidenceFirstRoadmapService`. Only after the new roadmap commits should it set `replacement_roadmap_id` and `status="completed"`.

GET responses remain read-only and expose `needs_rebuild` and any completed replacement ID. List responses may hide superseded legacy versions only after replacement completion; direct GET of the old ID remains available.

**Step 4: Add failing frontend mapping assertions**

Extend `api-mapping-check.ts` with:

```typescript
assert.deepEqual(roadmapRebuildAction({ needs_rebuild: true }), { kind: "rebuild" });
assert.deepEqual(
  roadmapRebuildAction({ replacement_roadmap_id: "new-id" }),
  { kind: "redirect", roadmapId: "new-id" },
);
```

Run:

```bash
rtk pnpm --dir front/curve test:api
```

Expected: helper/API method missing.

**Step 5: Implement frontend rebuild handling**

Add response fields and `rebuildRoadmap(id)` to `roadmapApi.ts`. Add a pure `roadmapRebuildAction()` mapper. In `RoadmapDetailPage`:

1. redirect immediately when a completed replacement ID exists;
2. issue one POST when `needs_rebuild` is true;
3. show a rebuild progress state;
4. navigate to the returned replacement;
5. show the backend domain error without replacing the old roadmap on failure.

Use a ref/query mutation guard so React Strict Mode cannot send duplicate POSTs.

**Step 6: Run backend and frontend tests**

```bash
rtk venv/bin/python -m pytest backend/tests/test_roadmap_rebuild.py -q
rtk pnpm --dir front/curve test:api
rtk pnpm --dir front/curve build
```

Expected: PASS.

**Step 7: Commit**

```bash
rtk git add backend/app/api/routes/roadmaps.py backend/app/repositories/roadmap_repository.py backend/tests/test_roadmap_rebuild.py front/curve/src/shared/api/roadmapApi.ts front/curve/src/shared/api/roadmapMappers.ts front/curve/src/pages/RoadmapDetail/RoadmapDetailPage.tsx front/curve/scripts/api-mapping-check.ts
rtk git commit -m "feat: rebuild legacy roadmaps with evidence"
```

## Task 8: Add benzene acceptance coverage and verify the whole system

**Files:**

- Create: `backend/tests/test_benzene_evidence_e2e.py`
- Create: `backend/scripts/verify_evidence_roadmap.py`
- Modify: `README.md`
- Modify: `backend/.env.example`

**Step 1: Write the deterministic end-to-end acceptance test**

Use the real FastAPI routes, temporary SQLite database, a fixture Chroma/fake-store corpus that mirrors the indexed Chemistry 2 and Chemistry 3 benzene passages, and deterministic planner/lesson model stubs. Exercise the same client flow:

1. create roadmap structure for `بنزن را از پایه و کامل توضیح بده`;
2. load roadmap detail;
3. open every node to generate its lesson;
4. inspect each saved RAG snapshot.

Assertions:

```python
assert roadmap["nodes"]
assert all(node["coverage_status"] in {"supported", "partial"} for node in roadmap["nodes"])
assert all(node["source_chunk_ids"] for node in roadmap["nodes"])
assert not any(term in all_titles for term in ("هوکل", "فریدل", "سولفوناسیون"))
assert all(lesson["status"] != "not_enough_rag_context" for lesson in lessons)
assert all(snapshot_anchor_ids(snapshot) == node["source_chunk_ids"] for node, snapshot in pairs)
```

**Step 2: Run the acceptance test and fix only integration gaps**

```bash
rtk venv/bin/python -m pytest backend/tests/test_benzene_evidence_e2e.py -q
```

Expected: PASS after wiring fixes; do not loosen assertions or add unsupported fixture content.

**Step 3: Add a real-server verification script**

Create a verification client that accepts `--base-url`, credentials/token via arguments or environment, and `--topic`. It should call the real API, generate a roadmap, open every lesson, print a compact JSON report, and exit non-zero if any node lacks anchors or any lesson reports insufficient context. It must not seed or modify the corpus.

Example:

```bash
rtk venv/bin/python backend/scripts/verify_evidence_roadmap.py \
  --base-url http://127.0.0.1:8680/api \
  --topic "بنزن را از پایه و کامل توضیح بده"
```

The script may create normal user-owned roadmap/lesson records because that is the behavior under verification; document this explicitly.

**Step 4: Document flags and uv startup**

Document:

```dotenv
ROADMAP_EVIDENCE_FIRST_ENABLED=true
ROADMAP_ENABLE_RERANKER=false
```

Add the local startup command using uv, not Docker:

```bash
rtk uv run uvicorn backend.app.main:app --host 127.0.0.1 --port 8680
```

Include rollback instructions: turn off only `ROADMAP_EVIDENCE_FIRST_ENABLED`; do not enable the reranker as a rollback mechanism.

**Step 5: Run the full verification suite**

```bash
rtk venv/bin/python -m pytest backend/tests -q
rtk pnpm --dir front/curve test:api
rtk pnpm --dir front/curve lint
rtk pnpm --dir front/curve build
```

Then start the local backend with uv and run the real-server benzene script. Inspect the JSON report and require:

- at least one roadmap node;
- zero unsupported nodes;
- 100% of nodes with anchors;
- 100% lesson-generation success;
- reranker reported disabled;
- at least one direct benzene anchor from the official chemistry corpus.

**Step 6: Commit**

```bash
rtk git add backend/tests/test_benzene_evidence_e2e.py backend/scripts/verify_evidence_roadmap.py README.md backend/.env.example
rtk git commit -m "test: verify grounded benzene roadmaps"
```

## Final release checkpoint

Before deployment:

1. Run `superpowers:verification-before-completion` and preserve the exact command outputs.
2. Review the diff for accidental corpus, database, `.env`, token, or generated lesson artifacts.
3. Confirm `ROADMAP_ENABLE_RERANKER=false` in the target VPS environment.
4. Deploy behind `ROADMAP_EVIDENCE_FIRST_ENABLED=true` with the old code path available only as a kill switch.
5. Run the real-server verification script against `http://185.130.50.240:8680/api/` using an authorized test account.
6. Compare coverage logs for accepted/rejected node counts; never log source text or credentials.
7. Only after successful replacement generation, allow the UI to redirect users from legacy roadmaps.

The feature is complete only when the benzene request creates a short, fully anchored textbook roadmap and every step generates a lesson without the generic “محتوای کافی نیست” fallback.
