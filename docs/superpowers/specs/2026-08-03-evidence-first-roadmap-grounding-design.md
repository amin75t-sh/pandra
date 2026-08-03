# Evidence-First Roadmap Grounding Design

## Context

The current roadmap flow asks an LLM to invent an ordered roadmap from a book
index and glossary, stores those nodes, and only searches for textbook evidence
when a student opens a node. This permits plausible but unsupported nodes to be
persisted. A local end-to-end run for «بنزن را از پایه و کامل توضیح بده» created
15 nodes, but only one lesson was fully grounded, three were partially grounded,
and eleven returned `not_enough_rag_context`.

The run exposed three independent causes:

1. The planner created topics absent from the textbook corpus, including Hückel's
   rule, nitration, sulfonation, and Friedel-Crafts reactions.
2. Most benzene nodes were pinned to Chemistry 3 even though the corpus's direct
   definition and structure coverage is in Chemistry 2.
3. With the reranker disabled, the current fallback replaces dense scores with
   synthetic positional scores near `1.0`, causing irrelevant candidates to be
   classified as sufficient.

The product decision is that roadmaps must be strictly limited to content in the
available official textbooks. Topics may span multiple books and grades, but
unsupported general knowledge must never become a roadmap node.

## Goals

- Build roadmap nodes only after finding real supporting textbook chunks.
- Derive book, grade, chapter, and page scope exclusively from chunk metadata.
- Support cross-book roadmaps ordered by educational prerequisites.
- Persist source anchors with every node so lesson generation is reproducible.
- Operate correctly with the reranker disabled, using real dense similarity plus
  lexical evidence.
- Prevent successful new roadmaps from containing nodes that later generate
  `not_enough_rag_context` lessons.
- Rebuild legacy roadmaps as new evidence-first versions without destroying the
  old roadmap before the replacement succeeds.

## Non-Goals

- Teaching material from model knowledge, the public web, or non-textbook
  sources.
- Enabling or deploying the reranker.
- Expanding the textbook corpus.
- Silently replacing an existing roadmap before a complete replacement is ready.
- Preserving unsupported legacy nodes merely to retain their original shape.

## Architecture

The standard roadmap flow becomes evidence-first:

```text
user request
  -> subject detection
  -> subject-wide coverage retrieval
  -> evidence filtering and clustering
  -> immutable CoverageManifest
  -> evidence-bound roadmap planning
  -> server-side node validation
  -> roadmap + anchored nodes persistence
  -> anchored lesson generation on node open
```

No book filter is applied before coverage discovery unless the user explicitly
selected a book. Without an explicit selection, retrieval searches every indexed
book for the detected subject. The server derives source scope from retrieved
metadata; the LLM cannot choose or relocate a node to another book.

## Components

### RoadmapCoverageService

`RoadmapCoverageService` accepts the user request, detected subject, and optional
explicit book selection. It runs subject-wide lexical and dense retrieval and
returns an immutable `CoverageManifest`.

Dense retrieval retains each vector store candidate's real cosine similarity.
Lexical retrieval finds normalized exact terms and phrases in textbook chunk
text. The two result sets are merged by `chunk_id`, retaining both signal scores.
No reranker call is made while reranking is disabled.

### CoverageManifestBuilder

The builder removes weak candidates and groups remaining chunks by canonical
topic, canonical book, grade, and chapter. Each evidence group records:

```json
{
  "id": "evidence-group-id",
  "canonical_topic": "بنزن و هیدروکربن‌های آروماتیک",
  "book_id": "shimi_11",
  "book": "شیمی ۲",
  "grade": "11",
  "chapter": "unknown",
  "chunk_ids": ["sh2-accf4709ab01945b"],
  "coverage_score": 0.91
}
```

The builder marks groups `supported`, `partial`, or `unsupported`. Unsupported
groups are excluded from the planner input. A group may be `supported` through a
strong lexical match even when its dense score alone is below the dense
threshold. Threshold values remain backend configuration and are tested against
fixed corpus fixtures.

### EvidenceBoundRoadmapPlanner

The planner receives only the user request and supported/partial evidence groups.
It may order, merge, and label those groups but may not introduce a topic without
an evidence group. It outputs `evidence_group_ids` for every node.

The server validates every planner node before persistence:

- every referenced evidence group exists in the manifest;
- every node resolves to at least one source chunk;
- source scope is recomputed from chunk metadata;
- no LLM-provided book, grade, chapter, page, or chunk ID is trusted;
- example, exercise, and review nodes require source content suitable for that
  node type;
- node count follows actual coverage rather than an artificial minimum.

Invalid nodes are removed. If removal leaves no teachable nodes, roadmap creation
fails and nothing is persisted.

### AnchoredLessonContextService

When a node is opened, the service starts from its persisted source anchors. It
may add nearby chunks only within the anchored subject/book/chapter scope. It may
not discard the anchors or perform an unbounded search from the node title.

If secondary expansion fails, lesson generation still receives the original
anchor snapshot. A successfully created evidence-first node must therefore never
fall into the generic no-context lesson solely because a later retrieval call
failed.

## Data Model

Add a `roadmap_coverage_snapshots` table:

| Field | Purpose |
| --- | --- |
| `id` | Snapshot identifier |
| `roadmap_id` | Owning roadmap |
| `subject` | Server-detected subject |
| `requested_topic` | Original roadmap request |
| `manifest_json` | Evidence groups and anchor payloads |
| `retrieval_method` | `lexical+dense(cosine)` |
| `coverage_version` | Manifest contract version, initially `1` |
| `created_at` | Audit timestamp |

Add these fields to `roadmap_nodes`:

| Field | Purpose |
| --- | --- |
| `canonical_topic` | Normalized teachable topic |
| `evidence_group_ids` | Manifest groups used by the node |
| `source_chunk_ids` | Immutable source anchors |
| `source_scope` | Server-derived book/grade/chapter metadata |
| `coverage_score` | Aggregated evidence confidence |
| `coverage_status` | `supported` or `partial` |
| `coverage_version` | `1` for evidence-first nodes, `0` for legacy nodes |

The coverage snapshot stores each anchor's `chunk_id`, source metadata,
`content_hash`, and normalized text. This makes an existing roadmap reproducible
after a vector index rebuild and prevents a missing index entry from erasing its
lesson source.

Add a `roadmap_replacements` table for legacy rebuilds:

| Field | Purpose |
| --- | --- |
| `id` | Replacement operation identifier |
| `legacy_roadmap_id` | Original roadmap retained for history |
| `replacement_roadmap_id` | New roadmap, nullable until creation succeeds |
| `status` | `building`, `created`, or `failed` |
| `error_code` | Explicit rebuild failure, nullable on success |
| `created_at` | Audit timestamp |
| `updated_at` | Last state transition |

## Retrieval Without a Reranker

The reranker remains disabled. The disabled path must not call the generic
`rerank()` fallback that assigns scores by list position. Roadmap retrieval uses:

1. real cosine similarity returned by the vector store;
2. normalized lexical phrase/token matching;
3. deterministic merge and deduplication by chunk ID;
4. explicit score calibration for `supported`, `partial`, and `unsupported`.

Candidate ordering must remain deterministic for identical corpus and query
inputs. Retrieval status is calculated from actual scores and lexical evidence,
not candidate count or synthetic values.

## API Behavior

The existing create/detail/lesson endpoint shapes remain compatible where
possible. New behavior and error codes are:

- `TOPIC_NOT_COVERED_BY_TEXTBOOKS`: no teachable evidence groups exist; no
  roadmap is saved.
- `ROADMAP_HAS_NO_SUPPORTED_NODES`: planner output contains no valid anchored
  nodes; no roadmap is saved.
- `ROADMAP_SOURCE_UNAVAILABLE`: an anchored source snapshot is corrupt or
  unavailable.
- generation/provider failures remain generation errors and must not be
  represented as insufficient textbook coverage.

If coverage is limited, the API returns a smaller roadmap containing only
grounded nodes. It does not pad the roadmap with unsupported prerequisites,
examples, exercises, or review steps.

`GET /api/roadmaps/{id}` reports `needs_rebuild=true` for legacy roadmaps and
includes an existing `replacement_roadmap_id` when a replacement has already
succeeded. The frontend responds to `needs_rebuild` by calling
`POST /api/roadmaps/{id}/rebuild` once. The rebuild endpoint uses the same
evidence-first structure transaction as new roadmap creation and returns the
replacement roadmap on success. Repeated calls are idempotent and return the
existing successful replacement.

## Legacy Roadmaps

A roadmap is legacy when its nodes have `coverage_version=0` or lack source
anchors. Opening a legacy roadmap exposes `needs_rebuild` to the frontend, which
initiates an evidence-first rebuild from the original `user_request` through the
explicit rebuild endpoint. A GET request never mutates roadmap state.

The rebuild creates a separate roadmap record and leaves the old roadmap and its
progress untouched until the new roadmap is fully validated and persisted. On
success, the new roadmap becomes active and the old roadmap is retained as the
superseded version. On failure, the old roadmap remains active and the API
returns the explicit rebuild error. No partially rebuilt roadmap becomes active.

The replacement relationship is stored explicitly so clients can navigate from
the old roadmap to the new one and the migration remains auditable.

## Error Handling and Invariants

- A node with zero validated anchors is never persisted as evidence-first.
- A source scope never comes from LLM output.
- A successful evidence-first roadmap contains at least one node.
- Every successful evidence-first lesson contains at least one validated source.
- `not_enough_rag_context` is not a valid terminal result for a successfully
  created evidence-first node. Missing/corrupt sources and model failures use
  their specific error paths.
- Database writes for a roadmap, coverage snapshot, and nodes are atomic.
- A legacy replacement is activated only after its complete transaction commits.

## Testing

### Unit tests

- Dense-only scoring preserves real cosine scores when reranking is disabled.
- Lexical matching finds the Chemistry 2 benzene chunk.
- Manifest grouping keeps Chemistry 2 definition coverage and Chemistry 3
  application coverage as separate evidence groups.
- Unsupported terms such as Hückel's rule, nitration, sulfonation, and
  Friedel-Crafts produce no evidence groups for the current corpus.
- Planner validation rejects invented evidence group IDs and empty anchors.
- Source scope is derived from chunk metadata even when LLM output disagrees.
- Anchored lesson context always includes the persisted source snapshots.

### Integration tests

- Creating a benzene roadmap produces only anchored Chemistry 2/Chemistry 3
  nodes and excludes unsupported advanced organic chemistry topics.
- Hydrating and generating every benzene node yields zero
  `not_enough_rag_context` lessons and at least one source per lesson.
- No-coverage requests return `TOPIC_NOT_COVERED_BY_TEXTBOOKS` without database
  writes.
- A legacy roadmap rebuild creates a separate validated roadmap and preserves
  the original when rebuilding fails.
- A successful rebuild activates the replacement only after all nodes and the
  coverage snapshot are committed.

### End-to-end acceptance

Use the same API flow as the frontend:

1. create an authenticated test user;
2. call `POST /api/roadmaps/generate/structure` for «بنزن را از پایه و کامل
   توضیح بده»;
3. hydrate every returned node;
4. generate every lesson;
5. assert every node has source anchors, every lesson has sources, and the count
   of `not_enough_rag_context` lessons is zero.

The pre-change baseline for this scenario is 15 nodes: 1 sufficient, 3 partial,
and 11 insufficient. The post-change acceptance condition is zero insufficient
nodes; the final number of nodes may be smaller because coverage, not padding,
determines roadmap size.

## Rollout and Observability

Deploy behind `ROADMAP_EVIDENCE_FIRST_ENABLED`. During initial rollout, record:

- evidence groups discovered per request;
- planner nodes proposed, accepted, merged, and rejected;
- anchored chunks per node;
- source books/grades represented in each roadmap;
- legacy rebuild success/failure;
- lesson grounding outcomes.

The flag controls creation and legacy rebuilding together so a roadmap cannot be
created under one contract and rebuilt under another. After the acceptance suite
and production metrics show zero unsupported persisted nodes, evidence-first
becomes the default and the legacy planner path can be removed in a separate
cleanup change.
