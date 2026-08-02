# Roadmap Planner Book Resolution and Errors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve frontend book IDs to the correct canonical book and deliver safe, specific Planner failure codes to the roadmap UI.

**Architecture:** Canonicalize book selection at the Planner boundary so every caller may use either `book_id` or display name. Introduce a typed `PlannerOutputError` for empty and invalid JSON responses, preserve its safe code through the async worker, and map both technical codes to one friendly Persian UI message.

**Tech Stack:** Python 3, FastAPI, SQLAlchemy/RQ, pytest, React/TypeScript, existing Node API mapping checks.

## Global Constraints

- The learner sees one friendly generic message for both Planner output failures.
- Backend monitoring retains `LLM_EMPTY_RESPONSE` versus `LLM_INVALID_JSON`.
- Raw model output and exception text must never enter the database or API response.
- Unknown generation failures remain `GENERATION_FAILED`.
- No automatic Planner retry and no provider/model change.

---

### Task 1: Canonical book resolution

**Files:**
- Modify: `ai/rag/roadmap_planner.py:37-64,141-164`
- Test: `backend/tests/test_multibook.py`

**Interfaces:**
- Consumes: `ai.config.books.get_book_meta(book_id=None, book=None, grade=None)`.
- Produces: `book_index(selected_book, selected_grade, user_request) -> dict` whose top-level `book` is canonical; `_planner_payload(...) -> dict` whose `selected_book` is the canonical display name.

- [ ] **Step 1: Write failing tests for ID and display-name inputs**

```python
def test_book_index_accepts_book_id_and_display_name():
    assert planner_book_index(selected_book="riazi_12")["book"] == "ریاضی ۳"
    assert planner_book_index(selected_book="ریاضی ۳")["book"] == "ریاضی ۳"

def test_planner_payload_canonicalizes_selected_book():
    payload = roadmap_planner._planner_payload("مشتق", "student", "riazi_12", None)
    assert payload["selected_book"] == "ریاضی ۳"
```

- [ ] **Step 2: Run tests and verify RED**

Run: `rtk python -m pytest backend/tests/test_multibook.py -q`

Expected: `riazi_12` resolves to the current fallback book instead of «ریاضی ۳».

- [ ] **Step 3: Implement canonical lookup**

```python
primary = TB.get_book_meta(book_id=selected_book, book=selected_book,
                           grade=selected_grade)
canonical_book = primary.get("book")
```

Use `canonical_book` in `_planner_payload["selected_book"]` while preserving the existing index and grade behavior.

- [ ] **Step 4: Run tests and verify GREEN**

Run: `rtk python -m pytest backend/tests/test_multibook.py -q`

Expected: both new tests pass.

- [ ] **Step 5: Commit the isolated book fix**

```bash
git add ai/rag/roadmap_planner.py backend/tests/test_multibook.py
git commit -m "fix: resolve roadmap book ids canonically"
```

### Task 2: Typed Planner output failures

**Files:**
- Modify: `ai/rag/roadmap_planner.py:133-138,359-394`
- Modify: `backend/app/api/routes/roadmaps.py:13-20,252-269`
- Test: `backend/tests/test_roadmaps.py`

**Interfaces:**
- Produces: `PlannerOutputError(error_code: str)` with safe codes `LLM_EMPTY_RESPONSE` and `LLM_INVALID_JSON`.
- Consumes downstream: `PlannerOutputError.error_code` only; never raw content.

- [ ] **Step 1: Write failing Planner and route tests**

```python
@pytest.mark.parametrize((reply, code), [
    ("", "LLM_EMPTY_RESPONSE"),
    ("not-json", "LLM_INVALID_JSON"),
])
def test_structure_planner_classifies_bad_model_output(monkeypatch, reply, code):
    monkeypatch.setattr(roadmap_planner, "chat", lambda *a, **k: reply)
    with pytest.raises(roadmap_planner.PlannerOutputError) as error:
        roadmap_planner.plan_roadmap_structure("مشتق")
    assert error.value.error_code == code
    assert reply not in str(error.value)
```

Add an API assertion that `/api/roadmaps/generate/structure` returns status `502` and `error.code` equal to the safe Planner code.

- [ ] **Step 2: Run tests and verify RED**

Run: `rtk python -m pytest backend/tests/test_roadmaps.py -q`

Expected: no `PlannerOutputError` exists and the endpoint returns generic `LLM_PROVIDER_ERROR`.

- [ ] **Step 3: Implement the typed boundary**

```python
class PlannerOutputError(RuntimeError):
    def __init__(self, error_code: str):
        self.error_code = error_code
        super().__init__(error_code)
```

In `plan_roadmap_structure`, explicitly reject `not raw.strip()` as `LLM_EMPTY_RESPONSE`; translate `JSONDecodeError` to `LLM_INVALID_JSON`; log only the safe code. In the route, translate the typed exception to `APIError(502, error.error_code, friendly_server_message)`.

- [ ] **Step 4: Run tests and verify GREEN**

Run: `rtk python -m pytest backend/tests/test_roadmaps.py -q`

Expected: typed Planner and route tests pass without exposing raw output.

- [ ] **Step 5: Commit the typed Planner boundary**

```bash
git add ai/rag/roadmap_planner.py backend/app/api/routes/roadmaps.py backend/tests/test_roadmaps.py
git commit -m "fix: classify invalid roadmap planner output"
```

### Task 3: Preserve safe errors through async jobs

**Files:**
- Modify: `backend/app/workers/adaptive_jobs.py:55-89`
- Test: `backend/tests/test_generation_queue.py`
- Test: `backend/tests/test_generation_job_api.py`

**Interfaces:**
- Consumes: `PlannerOutputError.error_code` from Task 2.
- Produces: persisted and serialized `GenerationJob.error_code` with no schema change.

- [ ] **Step 1: Write failing worker tests for both safe codes**

```python
@pytest.mark.parametrize("code", ["LLM_EMPTY_RESPONSE", "LLM_INVALID_JSON"])
def test_worker_preserves_safe_planner_error_code(monkeypatch, db, queue, user, session, code):
    def fail(*args, **kwargs):
        raise PlannerOutputError(code)
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", fail)
    job = queue.enqueue("roadmap", user.id, session.id, f"job-{code}", {})
    jobs_mod.run_generation_job(job.id)
    db.expire_all()
    assert db.get(GenerationJob, job.id).error_code == code
```

Keep the existing unknown-exception assertion for `GENERATION_FAILED`, and assert the job API returns the persisted safe code.

- [ ] **Step 2: Run tests and verify RED**

Run: `rtk python -m pytest backend/tests/test_generation_queue.py backend/tests/test_generation_job_api.py -q`

Expected: worker stores `GENERATION_FAILED` instead of the typed code.

- [ ] **Step 3: Catch only the typed safe exception separately**

```python
except PlannerOutputError as exc:
    error_code = exc.error_code
except Exception:
    error_code = "GENERATION_FAILED"
```

Use the same rollback/reload persistence path for both branches and emit only `error_code` in metrics.

- [ ] **Step 4: Run tests and verify GREEN**

Run: `rtk python -m pytest backend/tests/test_generation_queue.py backend/tests/test_generation_job_api.py -q`

Expected: safe codes survive polling; unknown exceptions remain generic.

- [ ] **Step 5: Commit worker propagation**

```bash
git add backend/app/workers/adaptive_jobs.py backend/tests/test_generation_queue.py backend/tests/test_generation_job_api.py
git commit -m "fix: propagate safe planner job errors"
```

### Task 4: Friendly frontend error message

**Files:**
- Modify: `front/curve/src/shared/api/adaptiveLearningMappers.ts:43-58`
- Modify: `front/curve/src/pages/AdaptiveLearning/components/GenerationStatus.tsx:6-34`
- Modify: `front/curve/scripts/api-mapping-check.ts`

**Interfaces:**
- Consumes: `GenerationJobResponse.status` and `GenerationJobResponse.error_code`.
- Produces: `jobStatusMessage(job) -> string` with one learner-safe message for both Planner output codes.

- [ ] **Step 1: Add failing mapping assertions**

```typescript
assertEqual(
  jobStatusMessage({ status: 'failed', error_code: 'LLM_EMPTY_RESPONSE' }),
  'پاسخ سرویس هوش مصنوعی کامل نبود. چند لحظه دیگر دوباره تلاش کن.',
)
assertEqual(
  jobStatusMessage({ status: 'failed', error_code: 'LLM_INVALID_JSON' }),
  'پاسخ سرویس هوش مصنوعی کامل نبود. چند لحظه دیگر دوباره تلاش کن.',
)
```

- [ ] **Step 2: Run mapping check and verify RED**

Run: `rtk npm run test:api`

Workdir: `front/curve`

Expected: both assertions receive the old generic failure message.

- [ ] **Step 3: Implement the safe mapper and pass `error_code` into it**

```typescript
const PLANNER_OUTPUT_ERROR = new Set(['LLM_EMPTY_RESPONSE', 'LLM_INVALID_JSON'])

export function jobStatusMessage(
  job: Pick<GenerationJobResponse, 'status' | 'error_code'>,
): string {
  if (job.status === 'failed' && job.error_code && PLANNER_OUTPUT_ERROR.has(job.error_code)) {
    return 'پاسخ سرویس هوش مصنوعی کامل نبود. چند لحظه دیگر دوباره تلاش کن.'
  }
  return JOB_STATUS_LABEL[job.status] ?? 'در حال پردازش…'
}
```

Update `GenerationStatus` props to include `error_code`.

- [ ] **Step 4: Run frontend verification**

Run: `rtk npm run test:api`  
Run: `rtk npm run lint`  
Run: `rtk npm run build`

Workdir: `front/curve`

Expected: mapping checks, lint, and production build pass; existing unrelated Fast Refresh warnings may remain.

- [ ] **Step 5: Commit the frontend message**

```bash
git add front/curve/src/shared/api/adaptiveLearningMappers.ts front/curve/src/pages/AdaptiveLearning/components/GenerationStatus.tsx front/curve/scripts/api-mapping-check.ts
git commit -m "fix: show actionable roadmap generation errors"
```

### Task 5: Integrated verification

**Files:**
- Verify only; no planned production changes.

**Interfaces:**
- Validates the complete contract from Planner selection through worker polling to UI copy.

- [ ] **Step 1: Run focused backend suite**

Run: `rtk python -m pytest backend/tests/test_multibook.py backend/tests/test_roadmaps.py backend/tests/test_generation_queue.py backend/tests/test_generation_job_api.py -q`

Expected: all focused backend tests pass.

- [ ] **Step 2: Run adaptive regression suite**

Run: `rtk python -m pytest backend/tests/test_adaptive_sessions.py backend/tests/test_adaptive_roadmap.py backend/tests/test_adaptive_e2e.py -q`

Expected: all adaptive roadmap flows pass.

- [ ] **Step 3: Check diff hygiene and error secrecy**

Run: `rtk git diff --check`  
Run: `rtk rg -n "LLM_EMPTY_RESPONSE|LLM_INVALID_JSON" ai backend front/curve/src front/curve/scripts`

Expected: no whitespace errors; raw reply content is never persisted or returned.
