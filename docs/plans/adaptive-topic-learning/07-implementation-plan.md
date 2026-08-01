# Adaptive Topic Learning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an authenticated, textbook-grounded adaptive learning session for one topic that moves through optional diagnosis, roadmap review, staged lessons, assessment, and user-approved roadmap adaptation.

**Architecture:** Add an `AdaptiveLearning` module beside the legacy roadmap module and reuse its planner, RAG retrieval, grounding validation, auth, and progress services through explicit adapters. Persist every roadmap and lesson revision, compute mastery with deterministic code, and run long generation work through RQ/Redis while the API exposes durable job state. Keep legacy roadmaps readable and route new sessions through dedicated `/api/adaptive-sessions` endpoints.

**Tech Stack:** Python 3.11, FastAPI 0.121.1, Pydantic 2.12.4, SQLAlchemy 2.0.44, RQ 2.10.0, redis-py 8.0.1, pytest 9.1.1, React 19.2.7, TypeScript 6.0.2, MUI 9.2.0, React Router 7.18.1.

## Global Constraints

- Version one supports exactly one textbook topic per adaptive session.
- Full-subject and multi-subject modes render as disabled controls labelled «به‌زودی».
- Diagnosis is optional; skipping requires `declared_level` with `weak`, `average`, or `strong`.
- AI may generate candidate content but never computes mastery or applies roadmap changes.
- Every adaptive endpoint requires authentication and ownership checks.
- No roadmap mutation is applied without explicit user confirmation.
- Textbook claims must reference validated chunk IDs from the saved source pack.
- Legacy roadmap records remain readable and are never converted automatically.
- Backend work follows red-green-refactor; each task ends with its focused tests and a commit.

---

## File map

### Backend files to create

- `backend/app/models/adaptive_learning.py`: session, version, mastery, evidence, proposal, lesson-stage, and generation-job tables.
- `backend/app/schemas/adaptive_learning.py`: API contracts and enums.
- `backend/app/repositories/adaptive_learning_repository.py`: ownership-scoped persistence and atomic version changes.
- `backend/app/services/adaptive_learning_service.py`: state-machine orchestration.
- `backend/app/services/diagnostic_service.py`: diagnostic creation and scoring.
- `backend/app/services/mastery_service.py`: deterministic mastery update rules.
- `backend/app/services/adaptive_roadmap_service.py`: candidate creation, validation, and activation.
- `backend/app/services/adaptive_lesson_service.py`: source-pack creation and staged lesson orchestration.
- `backend/app/services/adaptation_service.py`: deterministic proposal operations and validation.
- `backend/app/services/generation_queue.py`: RQ enqueue and idempotency adapter.
- `backend/app/workers/adaptive_jobs.py`: serializable RQ job functions.
- `backend/app/api/routes/adaptive_learning.py`: authenticated HTTP and SSE endpoints.
- `backend/tests/test_adaptive_security.py`: ownership and prompt-boundary tests.
- `backend/tests/test_adaptive_models.py`: persistence and state constraints.
- `backend/tests/test_mastery_service.py`: score, confidence, and thresholds.
- `backend/tests/test_adaptive_sessions.py`: session and diagnostic API.
- `backend/tests/test_adaptive_roadmap.py`: preview, validation, activation, and versions.
- `backend/tests/test_generation_queue.py`: durable job and idempotency behavior.
- `backend/tests/test_adaptive_lesson.py`: source packs, stages, attempts, and resume.
- `backend/tests/test_adaptation_service.py`: proposal and partial application.

### Frontend files to create

- `front/curve/src/shared/api/adaptiveLearningApi.ts`: exact adaptive API client and contracts.
- `front/curve/src/shared/types/adaptiveLearning.ts`: UI-facing domain types.
- `front/curve/src/pages/AdaptiveLearning/CreateTopicSessionPage.tsx`: scope, topic, goal, and time wizard.
- `front/curve/src/pages/AdaptiveLearning/DiagnosticPage.tsx`: optional one-question-at-a-time diagnostic.
- `front/curve/src/pages/AdaptiveLearning/RoadmapReviewPage.tsx`: roadmap preview and activation.
- `front/curve/src/pages/AdaptiveLearning/LearningSessionPage.tsx`: responsive session shell.
- `front/curve/src/pages/AdaptiveLearning/AdaptationReviewPage.tsx`: selectable roadmap diff.
- `front/curve/src/pages/AdaptiveLearning/components/LearningBookmark.tsx`: signature progress rail.
- `front/curve/src/pages/AdaptiveLearning/components/LessonStageCard.tsx`: one-stage lesson interaction.
- `front/curve/src/pages/AdaptiveLearning/components/GenerationStatus.tsx`: durable job progress and retry.
- `front/curve/src/pages/AdaptiveLearning/components/ScopeSelector.tsx`: active topic and disabled future modes.

### Existing files to modify

- `backend/app/database.py`: register adaptive models.
- `backend/app/config.py`: Redis URL, queue name, job timeout, and feature flag.
- `backend/app/main.py`: include adaptive router.
- `backend/app/api/routes/roadmaps.py`: close ownership gaps on node, lesson, quiz, and hydration routes.
- `backend/app/repositories/roadmap_repository.py`: add owner-scoped lookup helpers.
- `backend/requirements.txt`: add `rq==2.10.0` and `redis==8.0.1`.
- `docker-compose.yml`: add Redis and adaptive worker services.
- `front/curve/package.json`: add `@fontsource-variable/estedad`.
- `front/curve/src/theme/theme.ts`: assign Estedad to headings while preserving Vazirmatn body text.
- `front/curve/src/theme/tokens.ts`: add semantic learning-state tokens.
- `front/curve/src/app/router.tsx`: add authenticated adaptive routes.
- `front/curve/src/pages/Roadmap/RoadmapPage.tsx`: replace free-text modal entry with navigation to the wizard.

---

### Task 1: Close roadmap ownership gaps

**Files:**
- Modify: `backend/app/api/routes/roadmaps.py`
- Modify: `backend/app/repositories/roadmap_repository.py`
- Test: `backend/tests/test_adaptive_security.py`
- Modify: `backend/tests/test_roadmap_auth.py`

**Interfaces:**
- Produces: `RoadmapRepository.get_owned_roadmap(roadmap_id: str, user_id: str) -> Roadmap | None`
- Produces: `RoadmapRepository.get_owned_node(roadmap_id: str, node_id: str, user_id: str) -> RoadmapNode | None`

- [ ] **Step 1: Write failing ownership tests**

```python
def test_other_user_cannot_hydrate_generate_or_read_lesson(client, users, owned_roadmap):
    owner_headers, stranger_headers = users
    roadmap_id, node_id = owned_roadmap(owner_headers)
    paths = [
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/detail", None),
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/lesson", {"regenerate": False}),
        ("get", f"/api/roadmaps/{roadmap_id}/items/{node_id}/lesson", None),
    ]
    for method, path, body in paths:
        response = getattr(client, method)(path, headers=stranger_headers, json=body)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "ROADMAP_NOT_FOUND"
```

- [ ] **Step 2: Run the focused test and verify failure**

Run: `python -m pytest backend/tests/test_adaptive_security.py -q`  
Expected: FAIL because existing child-resource routes do not consistently enforce ownership.

- [ ] **Step 3: Add owner-scoped repository queries and require auth**

```python
def get_owned_roadmap(self, roadmap_id: str, user_id: str):
    return self.db.scalar(select(Roadmap).where(
        Roadmap.id == roadmap_id,
        Roadmap.user_id == user_id,
    ))

def get_owned_node(self, roadmap_id: str, node_id: str, user_id: str):
    return self.db.scalar(select(RoadmapNode).join(Roadmap).where(
        RoadmapNode.id == node_id,
        RoadmapNode.roadmap_id == roadmap_id,
        Roadmap.user_id == user_id,
    ))
```

Change child-resource endpoints to `user=Depends(get_current_user)` and resolve both roadmap and node through these helpers before calling lesson, quiz, or planner services.

- [ ] **Step 4: Run ownership and legacy regression tests**

Run: `python -m pytest backend/tests/test_adaptive_security.py backend/tests/test_roadmap_auth.py backend/tests/test_roadmaps.py -q`  
Expected: PASS; authenticated resources are isolated and legacy ownerless list/detail behavior remains covered only on legacy endpoints.

- [ ] **Step 5: Commit the security boundary**

```bash
git add backend/app/api/routes/roadmaps.py backend/app/repositories/roadmap_repository.py backend/tests/test_adaptive_security.py backend/tests/test_roadmap_auth.py
git commit -m "fix: enforce roadmap child resource ownership"
```

### Task 2: Persist adaptive learning sessions and versions

**Files:**
- Create: `backend/app/models/adaptive_learning.py`
- Create: `backend/app/schemas/adaptive_learning.py`
- Create: `backend/app/repositories/adaptive_learning_repository.py`
- Modify: `backend/app/database.py`
- Test: `backend/tests/test_adaptive_models.py`

**Interfaces:**
- Produces enums: `SessionStatus`, `NodeType`, `NodeStatus`, `EvidenceKind`, `JobStatus`, `ProposalStatus`
- Produces: `AdaptiveLearningRepository.create_session(user_id: str, request: CreateSessionRequest) -> LearningSession`
- Produces: `AdaptiveLearningRepository.get_owned_session(session_id: str, user_id: str) -> LearningSession | None`
- Produces: `AdaptiveLearningRepository.activate_roadmap(session_id: str, version_id: str, expected_version: int) -> RoadmapVersion`

- [ ] **Step 1: Write failing model tests**

```python
def test_session_defaults_to_draft(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, CreateSessionRequest(
        book_id="math-12", chapter_id="c5", topic_id="derivative",
        goal="learn", time_budget_minutes=60, declared_level="weak",
    ))
    assert session.status == "draft"
    assert session.current_roadmap_version_id is None

def test_roadmap_versions_are_monotonic(db, adaptive_session):
    repo = AdaptiveLearningRepository(db)
    first = repo.create_roadmap_version(adaptive_session.id, nodes=[], source="generated")
    second = repo.create_roadmap_version(adaptive_session.id, nodes=[], source="adapted")
    assert (first.version, second.version) == (1, 2)
```

- [ ] **Step 2: Run tests and verify missing-model failure**

Run: `python -m pytest backend/tests/test_adaptive_models.py -q`  
Expected: FAIL with import errors for adaptive models and repository.

- [ ] **Step 3: Add tables and strict request schemas**

Create SQLAlchemy models for `LearningSession`, `DiagnosticAttempt`, `RoadmapVersion`, `AdaptiveRoadmapNode`, `SkillMastery`, `MasteryEvidence`, `LessonVersion`, `LessonStage`, `LearningAttempt`, `AdaptationProposal`, and `GenerationJob`. Use UUID string primary keys, UTC timestamps, integer `version`, JSON operation/source fields, and foreign keys with `ondelete="CASCADE"` except immutable history references.

```python
class CreateSessionRequest(BaseModel):
    book_id: str = Field(min_length=1)
    chapter_id: str = Field(min_length=1)
    topic_id: str = Field(min_length=1)
    goal: Literal["learn", "remediate", "exam_review"]
    time_budget_minutes: Literal[30, 60, 90]
    target_date: date | None = None
    declared_level: Literal["weak", "average", "strong"] | None = None
```

Add `import backend.app.models.adaptive_learning` inside `init_db()` so new tables are registered.

- [ ] **Step 4: Implement repository transactions and optimistic version checks**

`activate_roadmap` must lock or conditionally update the session with `WHERE roadmap_version = expected_version`; raise `VersionConflict` when zero rows update. Version creation and activation occur in one transaction and repository methods use `flush()` without internal partial commits.

- [ ] **Step 5: Run model and migration tests**

Run: `python -m pytest backend/tests/test_adaptive_models.py backend/tests/test_db_migrate.py -q`  
Expected: PASS on both fresh and pre-existing SQLite schemas.

- [ ] **Step 6: Commit the persistence contract**

```bash
git add backend/app/models/adaptive_learning.py backend/app/schemas/adaptive_learning.py backend/app/repositories/adaptive_learning_repository.py backend/app/database.py backend/tests/test_adaptive_models.py
git commit -m "feat: add adaptive learning persistence model"
```

### Task 3: Implement deterministic mastery updates

**Files:**
- Create: `backend/app/services/mastery_service.py`
- Test: `backend/tests/test_mastery_service.py`

**Interfaces:**
- Produces: `MasteryState(score: float, confidence: float, evidence_count: int)`
- Produces: `update_mastery(current: MasteryState, result_percent: float, kind: EvidenceKind) -> MasteryState`
- Produces: `classify_mastery(state: MasteryState) -> Literal["weak", "learning", "acceptable", "mastered"]`

- [ ] **Step 1: Write boundary and recurrence tests**

```python
@pytest.mark.parametrize((score, confidence, label), [
    (39, .9, "weak"), (40, .9, "learning"), (70, .9, "acceptable"),
    (85, .4, "acceptable"), (85, .8, "mastered"),
])
def test_classification_requires_score_and_confidence(score, confidence, label):
    assert classify_mastery(MasteryState(score, confidence, 2)) == label

def test_final_assessment_has_more_effect_than_diagnostic():
    base = MasteryState(50, 0, 0)
    diagnostic = update_mastery(base, 100, EvidenceKind.DIAGNOSTIC)
    final = update_mastery(base, 100, EvidenceKind.FINAL_ASSESSMENT)
    assert final.score > diagnostic.score
    assert final.confidence > diagnostic.confidence
```

- [ ] **Step 2: Verify tests fail**

Run: `python -m pytest backend/tests/test_mastery_service.py -q`  
Expected: FAIL because the service does not exist.

- [ ] **Step 3: Implement weighted deterministic updates**

```python
WEIGHTS = {
    EvidenceKind.DIAGNOSTIC: 0.20,
    EvidenceKind.MICRO_CHECK: 0.30,
    EvidenceKind.NODE_ASSESSMENT: 0.45,
    EvidenceKind.FINAL_ASSESSMENT: 0.60,
}

def update_mastery(current, result_percent, kind):
    result = min(100.0, max(0.0, result_percent))
    weight = WEIGHTS[kind]
    score = current.score * (1 - weight) + result * weight
    confidence = min(1.0, current.confidence + weight * (1 - current.confidence))
    return MasteryState(round(score, 2), round(confidence, 3), current.evidence_count + 1)
```

`classify_mastery` returns `mastered` only for score at least 85, confidence at least 0.70, and at least two evidence records.

- [ ] **Step 4: Run mastery tests**

Run: `python -m pytest backend/tests/test_mastery_service.py -q`  
Expected: PASS with exact deterministic results.

- [ ] **Step 5: Commit the mastery engine**

```bash
git add backend/app/services/mastery_service.py backend/tests/test_mastery_service.py
git commit -m "feat: add deterministic skill mastery engine"
```

### Task 4: Add authenticated session and diagnostic APIs

**Files:**
- Create: `backend/app/services/diagnostic_service.py`
- Create: `backend/app/services/adaptive_learning_service.py`
- Create: `backend/app/api/routes/adaptive_learning.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_adaptive_sessions.py`

**Interfaces:**
- Consumes: `AdaptiveLearningRepository`, `update_mastery`
- Produces endpoints: `POST /api/adaptive-sessions`, `POST /{id}/diagnostic/start`, `POST /{id}/diagnostic/submit`, `POST /{id}/diagnostic/skip`, `GET /{id}`
- Produces: `DiagnosticService.start(session) -> DiagnosticResponse`
- Produces: `DiagnosticService.submit(session, answers) -> DiagnosticResultResponse`

- [ ] **Step 1: Write API tests for optional diagnosis and ownership**

```python
def test_skip_diagnostic_requires_declared_level(client, auth, session_id):
    missing = client.post(
        f"/api/adaptive-sessions/{session_id}/diagnostic/skip",
        headers=auth,
        json={},
    )
    assert missing.status_code == 400
    skipped = client.post(
        f"/api/adaptive-sessions/{session_id}/diagnostic/skip",
        headers=auth,
        json={"declared_level": "average"},
    )
    assert skipped.status_code == 200
    assert skipped.json()["status"] == "roadmap_generating"

def test_create_session_starts_as_draft(client, auth):
    response = client.post("/api/adaptive-sessions", headers=auth, json={
        "book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
        "goal": "learn", "time_budget_minutes": 60,
    })
    assert response.status_code == 201
    assert response.json()["status"] == "draft"

def test_submit_diagnostic_returns_skill_results(
    client, auth, session_id, diagnostic_answer_key
):
    started = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start", headers=auth)
    assert all("correct_answer" not in q for q in started.json()["questions"])
    answers = [
        {"question_id": q["id"], "answer": diagnostic_answer_key[q["id"]]}
        for q in started.json()["questions"]
    ]
    result = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/submit", headers=auth, json={"answers": answers})
    assert result.status_code == 200
    assert all("skill_id" in item for item in result.json()["skills"])
```

- [ ] **Step 2: Run tests and verify 404/import failures**

Run: `python -m pytest backend/tests/test_adaptive_sessions.py -q`  
Expected: FAIL because the router is not registered.

- [ ] **Step 3: Implement topic-bound diagnostic scoring**

Select 5–8 structured questions from validated topic/prerequisite chunks. Grade multiple-choice, boolean, numeric tolerance, and accepted short answers server-side. Persist answers as one `DiagnosticAttempt`, create one `MasteryEvidence` per tested skill, and move session status from `draft` to `diagnostic` and then `roadmap_generating`.

- [ ] **Step 4: Register the authenticated router**

```python
router = APIRouter(
    prefix="/api/adaptive-sessions",
    tags=["adaptive-learning"],
    dependencies=[Depends(get_current_user)],
)
```

Route functions still receive `user=Depends(get_current_user)` to pass `user.id` into every owner-scoped repository lookup.

- [ ] **Step 5: Run session, auth, and schema tests**

Run: `python -m pytest backend/tests/test_adaptive_sessions.py backend/tests/test_auth.py -q`  
Expected: PASS; a second user receives 404 for every session operation.

- [ ] **Step 6: Commit the session slice**

```bash
git add backend/app/services/diagnostic_service.py backend/app/services/adaptive_learning_service.py backend/app/api/routes/adaptive_learning.py backend/app/main.py backend/tests/test_adaptive_sessions.py
git commit -m "feat: add adaptive session and diagnostic API"
```

### Task 5: Generate, validate, preview, and activate roadmap versions

**Files:**
- Create: `backend/app/services/adaptive_roadmap_service.py`
- Modify: `backend/app/api/routes/adaptive_learning.py`
- Test: `backend/tests/test_adaptive_roadmap.py`

**Interfaces:**
- Consumes: `plan_roadmap_structure`, mastery states, validated book/topic IDs
- Produces: `validate_candidate(candidate: RoadmapCandidate, budget: int) -> ValidatedRoadmap`
- Produces endpoints: `POST /{id}/roadmap/generate`, `GET /{id}/roadmap/preview`, `POST /{id}/roadmap/activate`

- [ ] **Step 1: Write validator tests**

```python
def test_rejects_cycle_and_over_budget():
    candidate = roadmap_candidate(nodes=[
        node("a", 40, prerequisites=["b"]),
        node("b", 40, prerequisites=["a"]),
    ])
    with pytest.raises(InvalidRoadmap) as error:
        validate_candidate(candidate, budget=60)
    assert set(error.value.codes) == {"DEPENDENCY_CYCLE", "TIME_BUDGET_EXCEEDED"}

def test_requires_learning_practice_and_assessment():
    with pytest.raises(InvalidRoadmap, match="MISSING_NODE_TYPE"):
        validate_candidate(roadmap_candidate(nodes=[node("a", 30, type="learn")]), 30)
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest backend/tests/test_adaptive_roadmap.py -q`  
Expected: FAIL because validation and version endpoints are absent.

- [ ] **Step 3: Implement candidate normalization and validation**

Constrain output to 3–7 nodes with `skill_ids`, measurable `learning_objective`, `node_type`, `estimated_minutes`, prerequisite node keys, mastery target, and source chunk IDs. Validate source membership, total budget, acyclic dependencies, prerequisite order, and required node types. Retry the planner once with validator error codes; on the second failure build the deterministic sequence `learn → practice → assessment` from the selected topic blueprint.

- [ ] **Step 4: Persist preview before activation**

Generation creates an inactive `RoadmapVersion`. Activation requires `{ "version_id": "...", "expected_version": 0 }`, atomically updates the session pointer, and changes status to `active`. Preview returns no model name, prompt details, or internal evidence-map fields.

- [ ] **Step 5: Run focused and planner regression tests**

Run: `python -m pytest backend/tests/test_adaptive_roadmap.py backend/tests/test_multibook.py backend/tests/test_roadmaps.py -q`  
Expected: PASS; out-of-topic sources and stale activations are rejected.

- [ ] **Step 6: Commit the roadmap slice**

```bash
git add backend/app/services/adaptive_roadmap_service.py backend/app/api/routes/adaptive_learning.py backend/tests/test_adaptive_roadmap.py
git commit -m "feat: add validated adaptive roadmap previews"
```

### Task 6: Move long-running generation to RQ/Redis

**Files:**
- Modify: `backend/requirements.txt`
- Modify: `backend/app/config.py`
- Create: `backend/app/services/generation_queue.py`
- Create: `backend/app/workers/__init__.py`
- Create: `backend/app/workers/adaptive_jobs.py`
- Modify: `backend/app/api/routes/adaptive_learning.py`
- Modify: `docker-compose.yml`
- Test: `backend/tests/test_generation_queue.py`

**Interfaces:**
- Produces: `GenerationQueue.enqueue(kind: str, owner_id: str, session_id: str, idempotency_key: str, payload: dict) -> GenerationJob`
- Produces: `run_generation_job(job_id: str) -> None`
- Produces endpoints: `GET /api/generation-jobs/{id}` and `GET /api/generation-jobs/{id}/events`

- [ ] **Step 1: Pin compatible dependencies and configuration**

Add `rq==2.10.0` and `redis==8.0.1` to `backend/requirements.txt`. Add `REDIS_URL`, `ADAPTIVE_QUEUE_NAME`, `GENERATION_JOB_TIMEOUT_SECONDS=180`, and `ADAPTIVE_LEARNING_ENABLED` to settings with local defaults.

- [ ] **Step 2: Write queue idempotency and recovery tests**

```python
def test_same_idempotency_key_returns_same_job(queue, user, session):
    first = queue.enqueue("roadmap", user.id, session.id, "key-1", {})
    second = queue.enqueue("roadmap", user.id, session.id, "key-1", {})
    assert first.id == second.id

def test_stale_running_job_can_be_requeued(queue, stale_job):
    recovered = queue.recover_stale_jobs(now=stale_job.lease_expires_at + timedelta(seconds=1))
    assert recovered == [stale_job.id]
```

- [ ] **Step 3: Run tests and verify failure**

Run: `python -m pytest backend/tests/test_generation_queue.py -q`  
Expected: FAIL because `GenerationQueue` does not exist.

- [ ] **Step 4: Implement durable job records around RQ**

Create the database `GenerationJob` before calling `Queue.enqueue`. RQ receives only `job_id`; the worker opens its own database session, changes status through `queued`, `retrieving_sources`, `generating`, `validating`, and terminal state, and records sanitized error codes. Use RQ retry intervals `[5, 20]`, a 180-second timeout, and unique database constraint `(owner_id, idempotency_key)`.

- [ ] **Step 5: Add Redis and worker services**

```yaml
redis:
  image: redis:8-alpine
  command: ["redis-server", "--appendonly", "yes"]
worker:
  build: ./backend
  command: ["rq", "worker", "adaptive-generation", "--url", "redis://redis:6379/0"]
  depends_on: [redis]
```

- [ ] **Step 6: Run queue tests with an ephemeral Redis service**

Run: `docker compose up -d redis && python -m pytest backend/tests/test_generation_queue.py -q`  
Expected: PASS, including worker retry and duplicate-key tests.

- [ ] **Step 7: Commit the durable queue**

```bash
git add backend/requirements.txt backend/app/config.py backend/app/services/generation_queue.py backend/app/workers backend/app/api/routes/adaptive_learning.py backend/tests/test_generation_queue.py docker-compose.yml
git commit -m "feat: run adaptive generation through durable queue"
```

### Task 7: Build resumable textbook-grounded lesson stages

**Files:**
- Create: `backend/app/services/adaptive_lesson_service.py`
- Create: `backend/tests/test_adaptive_lesson.py`
- Modify: `backend/app/workers/adaptive_jobs.py`
- Modify: `backend/app/api/routes/adaptive_learning.py`

**Interfaces:**
- Consumes: `RoadmapRagContextService`, `RoadmapLessonService`, active roadmap version
- Produces: `prepare_lesson(session_id: str, node_id: str) -> LessonVersion`
- Produces: `submit_attempt(stage_id: str, user_id: str, answer: StructuredAnswer) -> AttemptResponse`
- Produces endpoints: `POST /{id}/nodes/{node_id}/lesson`, `GET /{id}/lesson/current`, `POST /{id}/stages/{stage_id}/attempts`

- [ ] **Step 1: Write source-pack, branching, and resume tests**

```python
def test_rejects_stage_with_unknown_source_chunk(service, session, node):
    with pytest.raises(UngroundedLesson):
        service.save_stage(session, node, stage(source_chunk_ids=["outside-pack"]))

def test_third_wrong_attempt_creates_remedial_stage(service, stage, user):
    for _ in range(3):
        response = service.submit_attempt(stage.id, user.id, {"choice": "wrong"})
    assert response.next_action == "remedial_stage"
    assert response.mastery_evidence.kind == "micro_check"
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest backend/tests/test_adaptive_lesson.py -q`  
Expected: FAIL because staged lesson persistence is absent.

- [ ] **Step 3: Implement immutable source packs and lesson versions**

Retrieve once per lesson version, save chunk ID, book, grade, chapter, page range, score, and normalized text hash. Generate a fixed lesson outline and first stage, then enqueue the next stage. Reject definitions, formulas, examples, or answers whose `source_chunk_ids` are absent from the saved pack.

- [ ] **Step 4: Implement deterministic structured grading**

Support multiple-choice, boolean, numeric tolerance, and accepted short answers. Attempt 1 returns `hint`; attempt 2 returns `simpler_explanation`; attempt 3 returns `remedial_stage`. Persist attempt before mastery evidence in one transaction and return the last saved stage on resume.

- [ ] **Step 5: Run lesson and grounding regressions**

Run: `python -m pytest backend/tests/test_adaptive_lesson.py backend/tests/test_quiz_grounding.py backend/tests/test_multibook.py -q`  
Expected: PASS; no source outside the selected book/topic reaches the response.

- [ ] **Step 6: Commit the lesson slice**

```bash
git add backend/app/services/adaptive_lesson_service.py backend/app/workers/adaptive_jobs.py backend/app/api/routes/adaptive_learning.py backend/tests/test_adaptive_lesson.py
git commit -m "feat: add resumable grounded lesson stages"
```

### Task 8: Generate and partially apply adaptation proposals

**Files:**
- Create: `backend/app/services/adaptation_service.py`
- Modify: `backend/app/api/routes/adaptive_learning.py`
- Test: `backend/tests/test_adaptation_service.py`

**Interfaces:**
- Produces operations: `add_node`, `remove_node`, `move_node`, `change_duration`
- Produces: `build_proposal(session_id: str) -> AdaptationProposal`
- Produces: `apply_proposal(proposal_id: str, operation_ids: list[str], expected_version: int) -> RoadmapVersion`

- [ ] **Step 1: Write rule and partial-apply tests**

```python
def test_low_prerequisite_inserts_remediation_before_dependency(service, session):
    proposal = service.build_proposal(session.id, mastery={"algebra": mastery(42, .8)})
    operation = proposal.operations[0]
    assert operation["type"] == "add_node"
    assert operation["before_node_id"] == "derivative-rules"

def test_partial_apply_revalidates_dependencies(service, proposal):
    with pytest.raises(InvalidSelection):
        service.apply_proposal(proposal.id, ["remove-prerequisite"], expected_version=1)
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest backend/tests/test_adaptation_service.py -q`  
Expected: FAIL because proposal rules do not exist.

- [ ] **Step 3: Implement transparent deterministic operations**

Apply thresholds from `02-roadmap-mastery-and-adaptation.md`: below 50 adds remediation, 50–69 adds practice, 70–84 keeps the path, and 85+ with sufficient confidence may remove repeated review. Each operation stores evidence IDs, time delta, and Persian explanation. AI may generate remedial content only after the operation is selected.

- [ ] **Step 4: Apply selected operations atomically**

Clone the active version, apply selected operations, run the same roadmap validator, insert a new version, update the session pointer with `expected_version`, and mark the proposal `applied`. An empty selection marks it `rejected` without changing the roadmap.

- [ ] **Step 5: Run adaptation and mastery tests**

Run: `python -m pytest backend/tests/test_adaptation_service.py backend/tests/test_mastery_service.py backend/tests/test_adaptive_roadmap.py -q`  
Expected: PASS for full, partial, rejected, and stale proposals.

- [ ] **Step 6: Commit adaptive revisions**

```bash
git add backend/app/services/adaptation_service.py backend/app/api/routes/adaptive_learning.py backend/tests/test_adaptation_service.py
git commit -m "feat: add user-approved roadmap adaptation"
```

### Task 9: Build the topic wizard, diagnostic, and roadmap review UI

**Files:**
- Create: `front/curve/src/shared/types/adaptiveLearning.ts`
- Create: `front/curve/src/shared/api/adaptiveLearningApi.ts`
- Create: `front/curve/src/pages/AdaptiveLearning/CreateTopicSessionPage.tsx`
- Create: `front/curve/src/pages/AdaptiveLearning/DiagnosticPage.tsx`
- Create: `front/curve/src/pages/AdaptiveLearning/RoadmapReviewPage.tsx`
- Create: `front/curve/src/pages/AdaptiveLearning/components/ScopeSelector.tsx`
- Create: `front/curve/src/pages/AdaptiveLearning/components/GenerationStatus.tsx`
- Modify: `front/curve/src/pages/Roadmap/RoadmapPage.tsx`
- Modify: `front/curve/src/app/router.tsx`
- Modify: `front/curve/scripts/api-mapping-check.ts`

**Interfaces:**
- Consumes the Task 4–6 HTTP contracts.
- Produces routes: `/app/learn/new`, `/app/learn/:id/diagnostic`, `/app/learn/:id/roadmap-review`.

- [ ] **Step 1: Add exact TypeScript contracts and API mapping checks**

```ts
export type LearningScope = 'topic' | 'subject' | 'multi_subject'
export type DeclaredLevel = 'weak' | 'average' | 'strong'
export interface CreateSessionInput {
  book_id: string
  chapter_id: string
  topic_id: string
  goal: 'learn' | 'remediate' | 'exam_review'
  time_budget_minutes: 30 | 60 | 90
  target_date?: string
  declared_level?: DeclaredLevel
}
```

Add every new route/method pair to `api-mapping-check.ts`, including auth headers and `Idempotency-Key` for generation calls.

- [ ] **Step 2: Change roadmap creation entry point**

Replace the free-text dialog in `RoadmapPage.tsx` with `nav('/app/learn/new')`. Do not remove legacy roadmap listing or legacy detail navigation.

- [ ] **Step 3: Implement the three-step wizard**

Render topic as the only enabled scope. Subject and multi-subject buttons use `disabled`, `aria-disabled="true"`, visible «به‌زودی» labels, and explanatory copy. Require book → chapter → topic selection from server-provided valid options, then goal and time. Offer diagnostic as the primary action and manual level as the secondary path.

- [ ] **Step 4: Implement one-question diagnostic and resumable state**

Show progress `current / total`, include «نمی‌دانم», avoid correctness feedback between questions, and route to generation after submit. Reloading reads session state and restores the unanswered question rather than restarting.

- [ ] **Step 5: Implement roadmap preview and job status**

`GenerationStatus` maps job statuses to the approved Persian messages. Preview shows total time, node type, objective, duration, and prerequisites, with actions «شروع این مسیر» and «تغییر تنظیمات».

- [ ] **Step 6: Run frontend contract, RTL, lint, and build checks**

Run: `cd front/curve && npm run test:api && npm run test:rtl && npm run lint && npm run build`  
Expected: all commands exit 0; no disabled future mode can create a session.

- [ ] **Step 7: Commit the creation flow**

```bash
git add front/curve/src/shared/types/adaptiveLearning.ts front/curve/src/shared/api/adaptiveLearningApi.ts front/curve/src/pages/AdaptiveLearning front/curve/src/pages/Roadmap/RoadmapPage.tsx front/curve/src/app/router.tsx front/curve/scripts/api-mapping-check.ts
git commit -m "feat: add adaptive topic creation flow"
```

### Task 10: Build the staged learning and adaptation UI

**Files:**
- Create: `front/curve/src/pages/AdaptiveLearning/LearningSessionPage.tsx`
- Create: `front/curve/src/pages/AdaptiveLearning/AdaptationReviewPage.tsx`
- Create: `front/curve/src/pages/AdaptiveLearning/components/LearningBookmark.tsx`
- Create: `front/curve/src/pages/AdaptiveLearning/components/LessonStageCard.tsx`
- Modify: `front/curve/src/theme/tokens.ts`
- Modify: `front/curve/src/theme/theme.ts`
- Modify: `front/curve/src/app/router.tsx`
- Modify: `front/curve/package.json`

**Interfaces:**
- Consumes stage, attempt, mastery, source-pack, and proposal responses from Tasks 7–8.
- Produces routes: `/app/learn/:id` and `/app/learn/:id/adaptation`.

- [ ] **Step 1: Add typography and semantic state tokens**

Add `@fontsource-variable/estedad` and configure headings to use Estedad while body and buttons remain Vazirmatn. Add `learningComplete`, `learningActive`, `learningReview`, and `learningLocked` tokens derived from the approved teal/amber/coral palette; do not introduce new decorative gradients or shadows.

- [ ] **Step 2: Implement the responsive learning shell**

Desktop uses a narrow roadmap column and main stage column. Mobile shows one stage with a compact top bookmark. `LearningBookmark` exposes text and icon states in addition to color and marks remedial nodes distinctly.

- [ ] **Step 3: Implement stage interaction and source disclosure**

Show one explanation/example/question at a time. Keep «ثبت پاسخ» sticky on mobile and disable it only when no answer and «نمی‌دانم» is not selected. Present «ساده‌تر توضیح بده», «یک مثال دیگر», and «راهنمایی» as secondary controls. Render source details under the collapsed label «از کجای کتاب؟».

- [ ] **Step 4: Implement selectable adaptation diff**

Render add/remove/move operations with checkboxes, evidence summary, per-operation time delta, total before/after time, «اعمال تغییرهای انتخاب‌شده», and «حفظ مسیر فعلی». A `409` reloads the current proposal and announces that the path changed elsewhere.

- [ ] **Step 5: Verify keyboard, RTL, reduced motion, and build**

Run: `cd front/curve && npm run test:api && npm run test:rtl && npm run lint && npm run build`  
Expected: all commands exit 0; focus order follows the visual order, direction icons are mirrored correctly, and animations stop under reduced motion.

- [ ] **Step 6: Commit the learning experience**

```bash
git add front/curve/package.json front/curve/src/theme front/curve/src/app/router.tsx front/curve/src/pages/AdaptiveLearning
git commit -m "feat: add adaptive staged learning experience"
```

### Task 11: Add feature flags, telemetry, quality gates, and full verification

**Files:**
- Modify: `backend/app/config.py`
- Modify: `backend/app/api/routes/adaptive_learning.py`
- Create: `backend/tests/test_adaptive_metrics.py`
- Create: `backend/tests/test_adaptive_e2e.py`
- Create: `backend/tests/fixtures/adaptive_topic_cases.json`
- Modify: `front/curve/src/pages/AdaptiveLearning/CreateTopicSessionPage.tsx`
- Modify: `docs/plans/adaptive-topic-learning/00-overview.md`

**Interfaces:**
- Produces metric events: `session_created`, `diagnostic_completed`, `roadmap_activated`, `stage_completed`, `mastery_reached`, `adaptation_applied`, `generation_failed`.
- Produces flags: `ADAPTIVE_LEARNING_ENABLED`, `ADAPTIVE_ADAPTATION_ENABLED`, `ADAPTIVE_ALLOWED_TOPIC_IDS`.

- [ ] **Step 1: Write feature-flag and metric tests**

```python
def test_disabled_feature_returns_not_found(client, auth, settings):
    settings.ADAPTIVE_LEARNING_ENABLED = False
    assert client.post("/api/adaptive-sessions", headers=auth, json=valid_session()).status_code == 404

def test_mastery_metric_contains_no_answer_text(metrics, completed_session):
    event = metrics.last("mastery_reached")
    assert set(event) >= {"session_id", "topic_id", "score", "confidence", "duration_seconds"}
    assert "answer" not in event
```

- [ ] **Step 2: Add server-side feature gates and sanitized events**

Return 404 while the main flag is off. Restrict internal rollout to configured topic IDs. The adaptation kill switch keeps lessons active but prevents proposal generation. Emit IDs, durations, score bands, status, and error codes; never emit phone number, free-answer text, prompts, or retrieved textbook text.

- [ ] **Step 3: Add golden topic fixtures and end-to-end scenarios**

The fixture must contain at least one math topic and one science topic, each with valid book/chapter/topic IDs, prerequisite skills, expected source pages, deterministic diagnostic answers, and expected adaptation rule. Test with diagnosis, without diagnosis, three wrong answers, partial proposal application, resume after disconnect, stale version, worker retry, and cross-user denial.

- [ ] **Step 4: Run the full backend suite**

Run: `python -m pytest backend/tests -q`  
Expected: PASS with no live AI or RAG network calls; provider boundaries are mocked.

- [ ] **Step 5: Run the full frontend suite**

Run: `cd front/curve && npm run test:api && npm run test:rtl && npm run lint && npm run build`  
Expected: all commands exit 0.

- [ ] **Step 6: Run a worker restart smoke test**

Run: `docker compose up -d redis worker backend && docker compose restart worker`  
Expected: a queued roadmap generation remains queryable and reaches `succeeded` or a sanitized terminal `failed` state after the worker returns.

- [ ] **Step 7: Record measured rollout gates**

Update `06-quality-and-rollout.md` only with observed pilot values for generation success, P95 first-stage latency, first-pass grounding validation, displayed unsupported-claim count, resume success, learning gain, and authorization failures. Do not enable the public flag unless all mandatory gates in that file pass.

- [ ] **Step 8: Commit quality and rollout controls**

```bash
git add backend/app/config.py backend/app/api/routes/adaptive_learning.py backend/tests/test_adaptive_metrics.py backend/tests/test_adaptive_e2e.py backend/tests/fixtures/adaptive_topic_cases.json front/curve/src/pages/AdaptiveLearning/CreateTopicSessionPage.tsx docs/plans/adaptive-topic-learning
git commit -m "test: add adaptive learning rollout gates"
```

---

## Final verification order

1. `python -m pytest backend/tests/test_adaptive_security.py backend/tests/test_adaptive_models.py backend/tests/test_mastery_service.py -q`
2. `python -m pytest backend/tests/test_adaptive_sessions.py backend/tests/test_adaptive_roadmap.py backend/tests/test_generation_queue.py -q`
3. `python -m pytest backend/tests/test_adaptive_lesson.py backend/tests/test_adaptation_service.py backend/tests/test_adaptive_e2e.py -q`
4. `python -m pytest backend/tests -q`
5. `cd front/curve && npm run test:api && npm run test:rtl && npm run lint && npm run build`
6. `docker compose up -d redis worker backend` followed by the generation/resume smoke scenario.
