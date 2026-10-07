# Final Exam: Access & Quality (Plan 1 of 4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the product decisions on access, quality and naming from the 2026-10-07 session:
- one free exam per subject, chosen by the learner
- chapter drill for subscribers only
- a «گزارش اشتباه» (report a mistake) button that auto-hides a question at 3 reports
- light-review publishing
- «همدرس» renamed to «پاندرابات»

**Architecture:**
- **Free picks:** one new table, `final_exam_free_picks`, unique on (user, subject).
- **Reports:** one new table, `final_exam_question_reports`, unique on (question, user). Questions get a nullable `hidden_at` and exams a `review_sample` list. Both are added by `_sync_missing_columns` (no Alembic).
- **Rules:** all rules stay in `FinalExamService` and `final_exam_publish`. Routes only translate HTTP.
- **Frontend:** the existing catalog/attempt pages gain a free-pick confirm dialog, a chapter lock and a report sheet.

**Tech Stack:** FastAPI, SQLAlchemy 2, starlette-admin 1.0.1, pytest; React 19 + MUI in `front/curve`.

**Spec:** `docs/superpowers/specs/2026-10-06-final-exam-bank-design.md`. The section «تصمیم‌های محصول (۱۵ مهر ۱۴۰۵)» is authoritative where it conflicts with earlier sections. This plan covers gap-list items ۱، ۲، ۷، ۸، ۱۲. Item ۱۳ is a manual rollout runbook (Task 9).

**Later plans** (not here):
- Plan 2: per-question «یادم بده / نقشهٔ راه / چت با پاندرابات» buttons, the end-of-session report, and in-app suggestions.
- Plan 3: the progress page and the success metric.
- Plan 4: content collection and ingest runbook.

## Global Constraints

- **Branch and checkout:** work on branch `feat/final-exam-bank`. The main checkout is on another branch (`feat/pay-as-you-go`), so work in a worktree of `feat/final-exam-bank`. Never switch the main checkout's branch.
- **Running tests:**
  - Backend: `venv/bin/python -m pytest …` from the web-pwa root. In a worktree, use the main checkout's venv by absolute path: `/Users/amin/programing/projact/ta-highschool/web-pwa/venv/bin/python -m pytest …`.
  - Frontend (pnpm is NOT installed): `./node_modules/.bin/tsc -b`, `./node_modules/.bin/oxlint`, `node scripts/api-mapping-check.ts`. The worktree has no `node_modules`; symlink it from the main checkout: `ln -s /Users/amin/programing/projact/ta-highschool/web-pwa/front/curve/node_modules front/curve/node_modules`.
- **Known baseline failure:** `test_billing_route_coverage.py::test_no_admin_routes_exist_unclassified` fails because the local `.env` mounts the admin panel. Leave it alone.
- **Product name:** «پاندرابات». Never write «همدرس» in anything user- or staff-visible.
- **Copy and codes:** learner/staff copy is Persian; error codes are English. Paywall refusals are 402 via `EntitlementService.check` (`PLAN_REQUIRED`/`QUOTA_EXCEEDED`). Rule conflicts are 409 via `errors.conflict(code, message, details)`.
- **"Entitled"** means the learner's plan grants `final_exam.open`: `EntitlementService.limits_for(user_id).get("final_exam.open") is not None`. Quota is charged only on a first paid open (`start_exam`).
- **Free pick:** exactly one exam per subject per learner, permanent, offered only to learners who are not entitled. Admin `is_free` stays as a promo override that opens an exam for everyone.
- **Chapter drill** requires entitlement and never charges quota.
- **Reports:** at most one report per (question, user). A question is auto-hidden when its count of **unresolved** reports is `>= settings.FINAL_EXAM_REPORT_HIDE_THRESHOLD` (default **3**).
- **Light review:** the questions that need full review are:
  - every question when the subject is in `{"farsi", "arabic", "english"}`;
  - every question when the exam has a page-level ingest warning (a warning not tied to one question);
  - otherwise, any question whose label is named in a warning (`سؤال X:` or `پاسخ X:`).

  The remaining questions are spot-checked through a random sample of `max(3, ceil(20%))` of them, capped at their count. Publishing requires every full-review question and every sampled question to be `approved`.
- **Commits:** end every commit message with a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. `.md` files are gitignored, so add them with `git add -f`.

## Review Focus

1. **Two free picks for one subject at once.** A double tap fires two requests. Exactly one pick must exist afterwards, and the losing request must get the same 409 as a later attempt would, not a 500. Pinned in Task 1.
2. **One user reporting the same question twice.** It counts once toward the hide threshold, and the second call is a harmless no-op. Pinned in Task 4.
3. **A question hidden mid-attempt:**
   - `view` still works.
   - The hidden question shows as under review, with no body and no answer.
   - Reveal and score refuse it with 409.
   - `maxTotal` and `graded_at` ignore it, so a learner can still complete the attempt.

   Pinned in Task 4.
4. **A page-level ingest warning** (e.g. «فایل سؤال صفحهٔ 4: خوانده نشد») means unknown questions may be broken, so every question needs full review. Pinned in Task 5.
5. **An entitled learner trying to free-pick.** They get a clear 409 `ALREADY_SUBSCRIBED`, and no pick row is written, so a later lapse does not leave a surprise pick. Pinned in Task 1.

---

### Task 1: Free pick: model, repository, service rules

**Files:**
- Modify: `backend/app/models/final_exam.py` (add `FinalExamFreePick`; import `UniqueConstraint`)
- Modify: `backend/app/repositories/final_exam_repository.py` (add `free_picks`, `add_free_pick`)
- Modify: `backend/app/services/final_exam_service.py` (docstring, `start_exam`, `pick_free`, `catalog`, `figure_path`)
- Test: `backend/tests/test_final_exam_service.py`

**Interfaces:**
- Produces:
  - `FinalExamFreePick(id, user_id, subject, exam_id, created_at)`
  - `FinalExamRepository.free_picks(user_id) -> dict[str, str]` (subject → exam_id)
  - `FinalExamRepository.add_free_pick(user_id, subject, exam_id) -> bool` (False if the unique constraint already held a pick)
  - `FinalExamService.pick_free(user_id, exam_id) -> dict` returns `{"subject": str, "examId": str}`
  - New 409 codes: `FREE_PICK_AVAILABLE` (details `{"examId", "subject"}`), `FREE_PICK_USED` (details `{"examId"}`), `ALREADY_SUBSCRIBED`.
  - Catalog subject gains `freePickExamId: str | None` and `canPickFree: bool`. Catalog exam gains `isFreePick: bool`.

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_final_exam_service.py`. Extend the import to `from backend.app.models.final_exam import FinalExam, FinalExamFreePick, FinalExamQuestion`.

```python
# ---- free pick (one exam per subject, learner's choice) -------------------
def test_free_user_without_pick_gets_free_pick_available(db):
    exam = _exam(db)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_exam("u1", exam.id)
    assert e.value.status_code == 409 and e.value.code == "FREE_PICK_AVAILABLE"
    assert e.value.details == {"examId": exam.id, "subject": "chemistry"}


def test_pick_then_open_without_charging(db):
    exam = _exam(db)
    svc = FinalExamService(db)
    assert svc.pick_free("u1", exam.id) == {"subject": "chemistry", "examId": exam.id}
    view = svc.start_exam("u1", exam.id)
    assert len(view["questions"]) == 2
    assert _used(db, "u1") == 0


def test_second_exam_of_same_subject_is_plan_required_after_pick(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    with pytest.raises(APIError) as e:
        svc.start_exam("u1", b.id)
    assert e.value.status_code == 402 and e.value.code == "PLAN_REQUIRED"


def test_pick_is_per_subject(db):
    chem, phys = _exam(db), _exam(db, subject="physics")
    svc = FinalExamService(db)
    svc.pick_free("u1", chem.id)
    svc.pick_free("u1", phys.id)
    assert svc.start_exam("u1", phys.id)["examId"] == phys.id


def test_picking_twice_same_exam_is_idempotent_other_exam_is_refused(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    assert svc.pick_free("u1", a.id) == {"subject": "chemistry", "examId": a.id}
    with pytest.raises(APIError) as e:
        svc.pick_free("u1", b.id)
    assert e.value.code == "FREE_PICK_USED" and e.value.details == {"examId": a.id}


# Review Focus 1: a double tap must not create two picks or a 500
def test_concurrent_pick_loser_gets_free_pick_used(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    db.add(FinalExamFreePick(user_id="u1", subject="chemistry", exam_id=a.id))
    db.commit()
    svc = FinalExamService(db)
    svc.repo.free_picks = lambda user_id: {}          # the race: the read saw no pick
    with pytest.raises(APIError) as e:
        svc.pick_free("u1", b.id)
    assert e.value.code == "FREE_PICK_USED"
    assert db.query(FinalExamFreePick).count() == 1


# Review Focus 5
def test_entitled_learner_cannot_free_pick(db):
    exam = _exam(db)
    with pytest.raises(APIError) as e:
        FinalExamService(db).pick_free("paid", exam.id)
    assert e.value.code == "ALREADY_SUBSCRIBED"
    assert db.query(FinalExamFreePick).count() == 0


def test_pick_of_unpublished_exam_is_404(db):
    exam = _exam(db, status="draft")
    with pytest.raises(APIError) as e:
        FinalExamService(db).pick_free("u1", exam.id)
    assert e.value.code == "EXAM_NOT_FOUND"


def test_catalog_shows_pick_state(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    s = svc.catalog("u1", None)["subjects"][0]
    assert s["canPickFree"] is True and s["freePickExamId"] is None
    svc.pick_free("u1", a.id)
    s = svc.catalog("u1", None)["subjects"][0]
    assert s["canPickFree"] is False and s["freePickExamId"] == a.id
    by_id = {e["id"]: e for e in s["exams"]}
    assert by_id[a.id]["isFreePick"] is True and by_id[a.id]["locked"] is False
    assert by_id[b.id]["isFreePick"] is False and by_id[b.id]["locked"] is True


def test_catalog_entitled_learner_cannot_pick(db):
    _exam(db)
    s = FinalExamService(db).catalog("paid", None)["subjects"][0]
    assert s["canPickFree"] is False and s["freePickExamId"] is None
```

Replace the existing `test_paid_exam_refuses_a_free_user_with_402` with this version, because a learner without a pick now gets the 409 offer first:

```python
def test_paid_exam_refuses_a_free_user_who_already_picked_with_402(db):
    picked, other = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", picked.id)
    with pytest.raises(APIError) as e:
        svc.start_exam("u1", other.id)
    assert e.value.status_code == 402 and e.value.code == "PLAN_REQUIRED"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py -q`
Expected: FAIL with `ImportError: cannot import name 'FinalExamFreePick'`.

- [ ] **Step 3: Add the model**

In `backend/app/models/final_exam.py`, change the sqlalchemy import to include `UniqueConstraint`, then append:

```python
class FinalExamFreePick(Base):
    """The one exam per subject a non-subscriber chose to open for free
    (spec «تصمیم‌های محصول»). Permanent: a pick is never changed or released."""
    __tablename__ = "final_exam_free_picks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(40))
    # No cascade: a published exam is archived, never deleted.
    exam_id: Mapped[str] = mapped_column(String(36), ForeignKey("final_exams.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "subject", name="uq_final_exam_free_pick_user_subject"),
    )
```

- [ ] **Step 4: Add the repository methods**

In `backend/app/repositories/final_exam_repository.py`:
- extend the model import with `FinalExamFreePick`;
- add `from sqlalchemy.exc import IntegrityError`;
- add these methods under `# ---- attempts`:

```python
    # ---- free picks ----------------------------------------------------------
    def free_picks(self, user_id: str) -> dict[str, str]:
        rows = self.db.execute(
            select(FinalExamFreePick.subject, FinalExamFreePick.exam_id)
            .where(FinalExamFreePick.user_id == user_id)).all()
        return {subject: exam_id for subject, exam_id in rows}

    def add_free_pick(self, user_id: str, subject: str, exam_id: str) -> bool:
        """False when another request already took this subject's pick."""
        self.db.add(FinalExamFreePick(user_id=user_id, subject=subject, exam_id=exam_id))
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True
```

- [ ] **Step 5: Implement the service rules**

In `backend/app/services/final_exam_service.py`:

1. Replace the module docstring's access-rule bullets with:

```python
The access rule, in one place:
  * an exam an admin marked free (`is_free`) is open to everyone;
  * a learner whose plan lacks `final_exam.open` may open exactly ONE exam per
    subject for free — the one they pick (`pick_free`); the pick is permanent;
  * a learner whose plan grants `final_exam.open` opens any exam; the quota is
    charged ONCE — the first time they open that exam; reopening is free;
  * chapter practice is for entitled learners only and never charges.
```

2. Replace `start_exam` with:

```python
    def start_exam(self, user_id: str, exam_id: str) -> dict:
        exam = self.repo.get_exam(exam_id)
        if exam is None or exam.status != "published":
            raise not_found("EXAM_NOT_FOUND", "این امتحان پیدا نشد.")
        picks = self.repo.free_picks(user_id)
        free_for_user = exam.is_free or picks.get(exam.subject) == exam.id
        first_paid_open = not free_for_user and not self.repo.has_exam_attempt(user_id, exam.id)
        if first_paid_open:
            if not self._entitled(user_id) and exam.subject not in picks:
                raise conflict("FREE_PICK_AVAILABLE",
                               "می‌توانی این امتحان را امتحان رایگانِ این درس انتخاب کنی.",
                               {"examId": exam.id, "subject": exam.subject})
            self.ent.check(user_id, FINAL_EXAM_OPEN)
        attempt = self.repo.add(FinalExamAttempt(
            user_id=user_id, mode="exam", exam_id=exam.id, subject=exam.subject,
            question_ids=[q.id for q in self.repo.questions_for_exam(exam.id)]))
        if first_paid_open:
            try:
                self.ent.consume(user_id, FINAL_EXAM_OPEN)
            except APIError:
                self.repo.delete(attempt)   # lost a race for the last unit
                raise
        return self.view(attempt)

    def pick_free(self, user_id: str, exam_id: str) -> dict:
        exam = self.repo.get_exam(exam_id)
        if exam is None or exam.status != "published":
            raise not_found("EXAM_NOT_FOUND", "این امتحان پیدا نشد.")
        if self._entitled(user_id):
            raise conflict("ALREADY_SUBSCRIBED", "اشتراک داری؛ همهٔ امتحان‌ها برایت باز است.")
        current = self.repo.free_picks(user_id).get(exam.subject)
        if current is None and self.repo.add_free_pick(user_id, exam.subject, exam.id):
            current = exam.id
        if current is None:          # lost a race: re-read what the winner stored
            current = self.repo.free_picks(user_id).get(exam.subject)
        if current != exam.id:
            raise conflict("FREE_PICK_USED", "امتحان رایگانِ این درس را قبلاً انتخاب کرده‌ای.",
                           {"examId": current})
        return {"subject": exam.subject, "examId": exam.id}
```

The concurrency test patches `free_picks` to always return `{}`. In that case `current` stays `None`, and the method raises `FREE_PICK_USED` with `examId: None`. The test asserts only the code and the row count, so this is fine.

3. In `catalog`, read the picks once:
   - right after `entitled = self._entitled(user_id)`, add `picks = self.repo.free_picks(user_id)`;
   - in the `s = subjects.setdefault(...)` dict, add `"freePickExamId": None if entitled else picks.get(e.subject), "canPickFree": not entitled and e.subject not in picks,`;
   - in each exam dict, add `"isFreePick": not entitled and picks.get(e.subject) == e.id,`;
   - change `"locked"` to:

```python
                "locked": not (e.is_free or entitled or a is not None or picks.get(e.subject) == e.id),
```

4. In `figure_path`, extend `allowed` with the pick:

```python
        allowed = self.repo.user_saw_exam(user_id, exam_id) or (
            exam.status == "published" and (
                exam.is_free or self._entitled(user_id)
                or self.repo.free_picks(user_id).get(exam.subject) == exam.id))
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py backend/tests/test_final_exam_models.py -q`
Expected: the new tests PASS. Tests that start chapter drills as `"u1"` may now fail; Task 2 fixes them. Do not commit failing tests: if any non-chapter test fails, fix it before committing.

- [ ] **Step 7: Commit**

```bash
git add backend/app/models/final_exam.py backend/app/repositories/final_exam_repository.py backend/app/services/final_exam_service.py backend/tests/test_final_exam_service.py
git commit -m "feat(final-exam): one free exam per subject, chosen by the learner"
```

---

### Task 2: Chapter drill for subscribers only

**Files:**
- Modify: `backend/app/services/final_exam_service.py` (`start_chapter`, chapter counts in `catalog`)
- Test: `backend/tests/test_final_exam_service.py`

**Interfaces:**
- Consumes: `_entitled` (existing).
- Produces:
  - `start_chapter` raises 402 `PLAN_REQUIRED` for a non-entitled learner, before any lookup.
  - Catalog chapter counts include every published question.
  - Catalog subject gains `chaptersLocked: bool` (`not entitled`).

- [ ] **Step 1: Update and add tests**

Replace `test_catalog_chapter_counts_match_what_the_learner_can_drill`, `test_chapter_practice_gives_a_free_user_only_free_questions` and `test_chapter_practice_402_when_only_paid_questions_exist` with:

```python
def test_catalog_chapter_counts_are_full_and_locked_for_free_users(db):
    _exam(db, is_free=True, year=1402)
    _exam(db, year=1403)
    free = FinalExamService(db).catalog("u1", None)["subjects"][0]
    assert free["chapters"] == [{"chapter": 1, "questionCount": 4}]
    assert free["chaptersLocked"] is True
    paid = FinalExamService(db).catalog("paid", None)["subjects"][0]
    assert paid["chaptersLocked"] is False


def test_chapter_practice_is_402_for_a_free_user_even_with_free_exams(db):
    _exam(db, is_free=True)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_chapter("u1", "chemistry", 1)
    assert e.value.status_code == 402 and e.value.code == "PLAN_REQUIRED"
```

In every remaining test that calls `start_chapter("u1", ...)`, change the user to `"paid"`, and keep the `reveal`/`set_scores`/`finish`/`get` calls on the same user. The tests affected include:
- `test_empty_chapter_is_404`
- `test_chapter_mode_reveals_immediately_and_cannot_finish`
- `test_reveal_of_a_question_outside_the_attempt_is_404`
- `test_scores_need_a_revealed_answer_and_a_valid_step`
- `test_total_and_graded_at_follow_the_scores`
- and any other test whose `grep -n 'start_chapter("u1"'` matches.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py -q`
Expected: FAIL. `chaptersLocked` is missing, and a free user's chapter drill is not refused.

- [ ] **Step 3: Implement**

Replace `start_chapter` with:

```python
    def start_chapter(self, user_id: str, subject: str, chapter: int) -> dict:
        if not self._entitled(user_id):
            self.ent.check(user_id, FINAL_EXAM_OPEN)        # raises PLAN_REQUIRED (402)
        limit = settings.FINAL_EXAM_CHAPTER_MAX_QUESTIONS
        pool = self.repo.chapter_questions(subject, chapter, None)
        picked = {q.id for q in random.sample(pool, min(len(pool), limit))}
        questions = [q for q in pool if q.id in picked]      # keep the natural order
        if not questions:
            raise not_found("CHAPTER_EMPTY", "برای این فصل هنوز سؤالی منتشر نشده است.")
        attempt = self.repo.add(FinalExamAttempt(
            user_id=user_id, mode="chapter", subject=subject, chapter=chapter,
            question_ids=[q.id for q in questions]))
        return self.view(attempt)
```

In `catalog`:
- replace the chapter-count loop body with `chapters[by_id[exam_id].subject][chapter] += 1`, and delete the two comment lines above it;
- add `"chaptersLocked": not entitled,` to the subject dict.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py backend/tests/test_final_exam_api.py -q`
Expected: PASS. If `test_final_exam_api.py` drives a chapter drill as a free user, switch that test to a subscribed user. Seed a `Plan` with `limits={"final_exam.open": {}}` and a matching active `Subscription` for the logged-in user, following the `db` fixture in `test_final_exam_service.py`.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/final_exam_service.py backend/tests/test_final_exam_service.py backend/tests/test_final_exam_api.py
git commit -m "feat(final-exam): chapter drill is for subscribers only"
```

---

### Task 3: API for free pick + catalog fields

**Files:**
- Modify: `backend/app/schemas/final_exam.py`
- Modify: `backend/app/api/routes/final_exam.py`
- Modify: `backend/app/api/routes/billing_gate.py` (`EXEMPT_ROUTES`)
- Test: `backend/tests/test_final_exam_api.py`

**Interfaces:**
- Consumes: `FinalExamService.pick_free`, and the catalog keys from Tasks 1–2.
- Produces:
  - `POST /api/final-exams/{exam_id}/free-pick`, returning `FreePickOut {subject, examId}`
  - `CatalogSubjectOut` gains `freePickExamId`, `canPickFree`, `chaptersLocked`
  - `CatalogExamOut` gains `isFreePick`

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_final_exam_api.py`:

```python
def test_free_pick_flow_over_http():
    h = _login()
    exam_id, _ = _exam(is_free=False)
    r = client.post(f"/api/final-exams/{exam_id}/attempts", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "FREE_PICK_AVAILABLE"
    assert r.json()["error"]["details"]["examId"] == exam_id
    r = client.post(f"/api/final-exams/{exam_id}/free-pick", headers=h)
    assert r.status_code == 200 and r.json() == {"subject": "chemistry", "examId": exam_id}
    cat = client.get("/api/final-exams/catalog", headers=h).json()["subjects"][0]
    assert cat["freePickExamId"] == exam_id and cat["canPickFree"] is False
    assert cat["exams"][0]["isFreePick"] is True and cat["exams"][0]["locked"] is False
    assert cat["chaptersLocked"] is True
    assert client.post(f"/api/final-exams/{exam_id}/attempts", headers=h).status_code == 200
```

If `_exam` in this file does not accept `is_free`, use the helper's existing signature. The current helper does take `is_free` and `figures`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_api.py -q`
Expected: FAIL. `/free-pick` returns 404/405, and the catalog has no `freePickExamId`.

- [ ] **Step 3: Implement**

In `backend/app/schemas/final_exam.py`:
- add `isFreePick: bool = False` to `CatalogExamOut`;
- add `freePickExamId: Optional[str] = None`, `canPickFree: bool = False` and `chaptersLocked: bool = True` to `CatalogSubjectOut`;
- append:

```python
class FreePickOut(BaseModel):
    subject: str
    examId: str
```

In `backend/app/api/routes/final_exam.py`, import `FreePickOut` and add the route before `/{exam_id}/attempts`:

```python
@router.post("/{exam_id}/free-pick", response_model=FreePickOut)
def pick_free_exam(exam_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return FinalExamService(db).pick_free(user.id, exam_id)
```

In `backend/app/api/routes/billing_gate.py`, add to `EXEMPT_ROUTES` in the final-exam block:

```python
    # records which single exam per subject a non-subscriber opens for free —
    # a choice, not a charge; the open itself is the gated call
    ("POST", "/api/final-exams/{exam_id}/free-pick"),
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_api.py backend/tests/test_billing_route_coverage.py -q`
Expected: the new test PASSes. The only route-coverage failure is the known baseline one.

- [ ] **Step 5: Commit**

```bash
git add backend/app/schemas/final_exam.py backend/app/api/routes/final_exam.py backend/app/api/routes/billing_gate.py backend/tests/test_final_exam_api.py
git commit -m "feat(final-exam): free-pick endpoint and catalog pick/lock fields"
```

---
### Task 4: Report a mistake + auto-hide

**Files:**
- Modify: `backend/app/models/final_exam.py` (`FinalExamQuestion.hidden_at`, new `FinalExamQuestionReport`, `REPORT_REASONS`)
- Modify: `backend/app/config.py` (`FINAL_EXAM_REPORT_HIDE_THRESHOLD`)
- Modify: `backend/app/repositories/final_exam_repository.py` (report methods; exclude hidden questions from new attempts and counts)
- Modify: `backend/app/services/final_exam_service.py` (`report`, hidden handling in `start_exam`, `view`, `reveal`, `set_scores`)
- Modify: `backend/app/schemas/final_exam.py`, `backend/app/api/routes/final_exam.py`, `backend/app/api/routes/billing_gate.py`
- Test: `backend/tests/test_final_exam_service.py`, `backend/tests/test_final_exam_api.py`

**Interfaces:**
- Produces:
  - `FinalExamQuestion.hidden_at: Optional[datetime]`
  - `FinalExamQuestionReport(id, question_id, user_id, reason, note, created_at, resolved_at)`
  - `REPORT_REASONS = ("text", "answer", "score", "figure", "other")`
  - `FinalExamService.report(user_id, attempt_id, question_id, reason: str, note: str) -> {"reported": True, "alreadyReported": bool}`
  - Attempt question items gain `underReview: bool`
  - New 409 code `QUESTION_UNDER_REVIEW`
  - Route `POST /api/final-exams/attempts/{attempt_id}/questions/{question_id}/report` with body `{"reason": str, "note": str?}`

- [ ] **Step 1: Write the failing service tests**

Add to `backend/tests/test_final_exam_service.py`. Extend the model import with `FinalExamQuestionReport`.

```python
# ---- report a mistake --------------------------------------------------------
def _three_learners_on(db, exam):
    svc = FinalExamService(db)
    return svc, [svc.start_exam(u, exam.id) for u in ("u1", "u2", "u3")]


def test_report_is_recorded_once_per_user(db):
    exam = _exam(db, is_free=True)
    svc, (a, *_rest) = _three_learners_on(db, exam)
    qid = a["questions"][0]["id"]
    assert svc.report("u1", a["id"], qid, "text", "  غلط تایپی  ") == {"reported": True, "alreadyReported": False}
    # Review Focus 2: the same learner reporting again is a no-op, not a second vote
    assert svc.report("u1", a["id"], qid, "answer", "") == {"reported": True, "alreadyReported": True}
    assert db.query(FinalExamQuestionReport).count() == 1
    assert db.query(FinalExamQuestionReport).one().note == "غلط تایپی"


def test_three_reports_hide_the_question(db, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_REPORT_HIDE_THRESHOLD", 3)
    exam = _exam(db, is_free=True)
    svc, attempts = _three_learners_on(db, exam)
    qid = attempts[0]["questions"][0]["id"]
    for user, a in zip(("u1", "u2"), attempts):
        svc.report(user, a["id"], qid, "text", "")
    assert db.get(FinalExamQuestion, qid).hidden_at is None
    svc.report("u3", attempts[2]["id"], qid, "text", "")
    assert db.get(FinalExamQuestion, qid).hidden_at is not None


def test_report_of_a_question_outside_the_attempt_is_404(db):
    exam, other = _exam(db, is_free=True), _exam(db, is_free=True, year=1402)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    with pytest.raises(APIError) as e:
        svc.report("u1", a["id"], other.questions[0].id, "text", "")
    assert e.value.code == "QUESTION_NOT_IN_ATTEMPT"


# Review Focus 3: a question hidden mid-attempt must not break the attempt
def test_hidden_question_mid_attempt(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    q1, q2 = (q["id"] for q in a["questions"])
    db.get(FinalExamQuestion, q2).hidden_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    view = svc.finish("u1", a["id"])
    hidden = next(q for q in view["questions"] if q["id"] == q2)
    assert hidden["underReview"] is True and hidden["bodyMd"] == "" and hidden["figures"] == []
    assert view["maxTotal"] == 1.25
    for call in (lambda: svc.reveal("u1", a["id"], q2),
                 lambda: svc.set_scores("u1", a["id"], {q2: 0.25})):
        with pytest.raises(APIError) as e:
            call()
        assert e.value.code == "QUESTION_UNDER_REVIEW"
    svc.reveal("u1", a["id"], q1)
    done = svc.set_scores("u1", a["id"], {q1: 1.0})
    assert done["gradedAt"] is not None and done["totalScore"] == 1.0


def test_hidden_question_is_left_out_of_new_attempts_and_counts(db):
    exam = _exam(db, is_free=True, n=3)
    hidden = exam.questions[0]
    hidden.hidden_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    svc = FinalExamService(db)
    assert hidden.id not in [q["id"] for q in svc.start_exam("u1", exam.id)["questions"]]
    assert hidden.id not in [q["id"] for q in svc.start_chapter("paid", "chemistry", 1)["questions"]]
    assert svc.catalog("u1", None)["subjects"][0]["exams"][0]["questionCount"] == 2
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py -q`
Expected: FAIL with `ImportError: cannot import name 'FinalExamQuestionReport'`.

- [ ] **Step 3: Model and config**

In `backend/app/models/final_exam.py`:
- add `REPORT_REASONS = ("text", "answer", "score", "figure", "other")` under `ATTEMPT_MODES`;
- add this column to `FinalExamQuestion`, after `review_status`:

```python
    # Set when learner reports reach FINAL_EXAM_REPORT_HIDE_THRESHOLD; cleared by
    # staff ("رفع گزارش‌ها"). Nullable so _sync_missing_columns can add it.
    hidden_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
```

Then append:

```python
class FinalExamQuestionReport(Base):
    """A learner's «گزارش اشتباه» on one question. One per (question, user)."""
    __tablename__ = "final_exam_question_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("final_exam_questions.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("question_id", "user_id", name="uq_final_exam_report_question_user"),
    )
```

In `backend/app/config.py`, under `FINAL_EXAM_FIGURES_DIR`, add:

```python
    FINAL_EXAM_REPORT_HIDE_THRESHOLD: int = 3   # unresolved reports that hide a question
```

- [ ] **Step 4: Repository**

In `backend/app/repositories/final_exam_repository.py`, extend the model import with `FinalExamQuestionReport` and add:

```python
    # ---- reports ------------------------------------------------------------
    def add_report(self, question_id: str, user_id: str, reason: str, note: str) -> bool:
        """False when this user already reported this question."""
        self.db.add(FinalExamQuestionReport(question_id=question_id, user_id=user_id,
                                            reason=reason, note=note))
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True

    def unresolved_report_count(self, question_id: str) -> int:
        return self.db.execute(
            select(func.count()).select_from(FinalExamQuestionReport)
            .where(FinalExamQuestionReport.question_id == question_id,
                   FinalExamQuestionReport.resolved_at.is_(None))).scalar_one()
```

Then add the hidden filter `FinalExamQuestion.hidden_at.is_(None)` to the `.where(...)` of `question_counts`, `chapters_for_exams` and `chapter_questions`. Do NOT add it to `questions_for_exam`: `user_saw_exam` and admin code read every question.

- [ ] **Step 5: Service**

In `backend/app/services/final_exam_service.py`:

1. In `start_exam`, change the `question_ids=` line to:

```python
            question_ids=[q.id for q in self.repo.questions_for_exam(exam.id) if q.hidden_at is None]))
```

2. In `view`, build the item for a hidden question without its content:

```python
            if q.hidden_at is not None:
                items.append({"id": q.id, "label": q.label, "bodyMd": "", "figures": [],
                              "maxScore": q.max_score, "revealed": False, "selfScore": None,
                              "answer": None, "underReview": True})
                continue
```

   Insert this right after `if q is None: continue`. Add `"underReview": False` to the normal item dict. Change the `maxTotal` line to `"maxTotal": sum(i["maxScore"] for i in items if not i["underReview"]),`.

3. In `reveal`, after `q` is loaded and before the revealed-list update:

```python
        if q.hidden_at is not None:
            raise conflict("QUESTION_UNDER_REVIEW", "این سؤال در حال بررسی است.")
```

4. Replace `set_scores` with:

```python
    def set_scores(self, user_id: str, attempt_id: str, scores: dict[str, float]) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        ids = set(attempt.question_ids or [])
        revealed = set(attempt.revealed or [])
        qs = self.repo.questions_by_ids(ids)
        visible = {qid for qid in ids if qid in qs and qs[qid].hidden_at is None}
        for qid, score in scores.items():
            if qid not in ids or qid not in qs:
                raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
            if qid not in visible:
                raise conflict("QUESTION_UNDER_REVIEW", "این سؤال در حال بررسی است.")
            if qid not in revealed:
                raise conflict("ANSWER_NOT_REVEALED", "اول جواب این سؤال را ببین، بعد نمره بده.")
            if not is_valid_score(float(score), qs[qid].max_score):
                raise APIError(422, "INVALID_SCORE",
                               "نمره باید بین ۰ و بارم سؤال و مضربی از ۰٫۲۵ باشد.")
        merged = {**(attempt.self_scores or {}), **{k: float(v) for k, v in scores.items()}}
        attempt.self_scores = merged
        attempt.total_score = round(sum(v for k, v in merged.items() if k in visible), 2)
        if attempt.graded_at is None and visible and visible <= set(merged):
            attempt.graded_at = _now()
        self.repo.save(attempt)
        return self.view(attempt)
```

5. Add the report method (import `REPORT_REASONS` from the models module):

```python
    def report(self, user_id: str, attempt_id: str, question_id: str,
               reason: str, note: str) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        q = self.repo.questions_by_ids([question_id]).get(question_id)
        if question_id not in (attempt.question_ids or []) or q is None:
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if reason not in REPORT_REASONS:
            raise APIError(422, "INVALID_REASON", "نوع گزارش نامعتبر است.")
        created = self.repo.add_report(question_id, user_id, reason, (note or "").strip()[:500])
        if created and q.hidden_at is None and \
                self.repo.unresolved_report_count(question_id) >= settings.FINAL_EXAM_REPORT_HIDE_THRESHOLD:
            q.hidden_at = _now()
            self.repo.save(q)
        return {"reported": True, "alreadyReported": not created}
```

- [ ] **Step 6: Schema, route, gate, API test**

In `backend/app/schemas/final_exam.py`, add `underReview: bool = False` to `AttemptQuestionOut`, then append:

```python
class ReportRequest(BaseModel):
    reason: Literal["text", "answer", "score", "figure", "other"]
    note: Optional[str] = Field(default="", max_length=500)


class ReportOut(BaseModel):
    reported: bool
    alreadyReported: bool
```

In the routes file, import `ReportRequest, ReportOut` and add:

```python
@router.post("/attempts/{attempt_id}/questions/{question_id}/report", response_model=ReportOut)
def report_question(attempt_id: str, question_id: str, req: ReportRequest,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    return FinalExamService(db).report(user.id, attempt_id, question_id, req.reason, req.note or "")
```

In `billing_gate.py` `EXEMPT_ROUTES`, in the final-exam block:

```python
    # a learner flagging a wrong question — never metered
    ("POST", "/api/final-exams/attempts/{attempt_id}/questions/{question_id}/report"),
```

Add to `backend/tests/test_final_exam_api.py`:

```python
def test_report_endpoint():
    h = _login()
    exam_id, qid = _exam()
    a = client.post(f"/api/final-exams/{exam_id}/attempts", headers=h).json()
    r = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/report",
                    json={"reason": "answer", "note": "پاسخ با کتاب نمی‌خواند"}, headers=h)
    assert r.status_code == 200 and r.json() == {"reported": True, "alreadyReported": False}
    bad = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/report",
                      json={"reason": "spam"}, headers=h)
    assert bad.status_code == 400
```

Malformed bodies are 400 `BAD_REQUEST` through the app-wide handler, not 422.

- [ ] **Step 7: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py backend/tests/test_final_exam_api.py backend/tests/test_billing_route_coverage.py -q`
Expected: PASS, apart from the known baseline failure.

- [ ] **Step 8: Commit**

```bash
git add backend/app/models/final_exam.py backend/app/config.py backend/app/repositories/final_exam_repository.py backend/app/services/final_exam_service.py backend/app/schemas/final_exam.py backend/app/api/routes/final_exam.py backend/app/api/routes/billing_gate.py backend/tests/test_final_exam_service.py backend/tests/test_final_exam_api.py
git commit -m "feat(final-exam): report a mistake; auto-hide a question at the threshold"
```

---

### Task 5: Light-review publishing + report handling in the admin panel

**Files:**
- Modify: `backend/app/models/final_exam.py` (`FinalExam.review_sample`)
- Modify: `backend/app/services/final_exam_publish.py` (full-review rules, sample, publish rule, `resolve_question_reports`)
- Modify: `backend/app/admin/final_exam_preview.py` (badges)
- Modify: `backend/app/admin/views.py` (sample action, resolve action, reports view, registration)
- Test: `backend/tests/test_final_exam_admin.py`

**Interfaces:**
- Consumes: `FinalExamQuestion.hidden_at`, `FinalExamQuestionReport` (Task 4).
- Produces:
  - `FinalExam.review_sample: list[str]` (question ids; `None` on old rows)
  - `FULL_REVIEW_SUBJECTS`
  - `full_review_ids(exam) -> set[str]`
  - `draw_review_sample(exam, rng=random) -> list[str]`
  - `publish_exam`, which now requires full-review ∪ sample to be approved
  - `resolve_question_reports(db, question) -> int`

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_final_exam_admin.py`:
- extend the imports with `import random`, `from datetime import datetime`;
- extend the model import with `FinalExamQuestionReport`;
- extend the publish import with `FULL_REVIEW_SUBJECTS, draw_review_sample, full_review_ids, resolve_question_reports`.

```python
def _exam_n(db, n=10, *, subject="chemistry", warnings=(), approved=()):
    exam = FinalExam(subject=subject, title_fa="شیمی ۳", tracks=["riazi"], session_label="دی ۱۴۰۳",
                     year=1403, status="draft", total_score=float(n), ingest_warnings=list(warnings))
    for i in range(n):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md="سؤال", max_score=1.0,
            official_answer_md="پاسخ", review_status="approved" if str(i + 1) in approved else "draft"))
    db.add(exam)
    db.commit()
    return exam


def test_full_review_is_everything_for_language_subjects(db):
    assert FULL_REVIEW_SUBJECTS == {"farsi", "arabic", "english"}
    exam = _exam_n(db, 4, subject="arabic")
    assert full_review_ids(exam) == {q.id for q in exam.questions}


def test_full_review_follows_question_warnings(db):
    exam = _exam_n(db, 4, warnings=["سؤال 2: بارم خوانده نشد.", "پاسخ 3: سؤالی با این شماره پیدا نشد.",
                                    "جمع بارم‌ها 19 است، نه 20."])
    labels = {q.label for q in exam.questions if q.id in full_review_ids(exam)}
    assert labels == {"2", "3"}


# Review Focus 4
def test_page_level_warning_means_full_review_of_everything(db):
    exam = _exam_n(db, 4, warnings=["فایل سؤال صفحهٔ 4: خوانده نشد (vision reply is not JSON)."])
    assert full_review_ids(exam) == {q.id for q in exam.questions}


def test_sample_size_is_20_percent_min_3_of_the_rest(db):
    exam = _exam_n(db, 20, warnings=["سؤال 1: بارم خوانده نشد."])
    sample = draw_review_sample(exam, random.Random(1))
    full = full_review_ids(exam)
    assert len(sample) == 4 and not (set(sample) & full)        # ceil(0.2 * 19) = 4
    small = _exam_n(db, 2)
    assert len(draw_review_sample(small, random.Random(1))) == 2  # capped at what exists


def test_publish_with_light_review(db):
    exam = _exam_n(db, 10, warnings=["سؤال 1: بارم خوانده نشد."])
    with pytest.raises(PublishError) as e:
        publish_exam(db, exam)
    assert "نمونهٔ تصادفی" in str(e.value)
    exam.review_sample = draw_review_sample(exam, random.Random(2))
    db.commit()
    with pytest.raises(PublishError):
        publish_exam(db, exam)                                     # sample + Q1 not approved yet
    for q in exam.questions:
        if q.label == "1" or q.id in exam.review_sample:
            q.review_status = "approved"
    db.commit()
    publish_exam(db, exam)                                         # the other 6 stay draft
    assert exam.status == "published"


def test_fully_approved_exam_needs_no_sample(db):
    exam = _exam_n(db, 4, approved={"1", "2", "3", "4"})
    publish_exam(db, exam)
    assert exam.status == "published"


def test_resolve_question_reports_unhides(db):
    exam = _exam_n(db, 2)
    q = exam.questions[0]
    q.hidden_at = datetime(2026, 10, 7)
    db.add_all([FinalExamQuestionReport(question_id=q.id, user_id=f"u{i}", reason="text")
                for i in range(3)])
    db.commit()
    assert resolve_question_reports(db, q) == 3
    assert q.hidden_at is None
    assert all(r.resolved_at is not None for r in db.query(FinalExamQuestionReport))
```

If this file's `db` fixture is named differently, use the existing one. It is the in-memory `db` fixture already used by the publish tests.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_admin.py -q`
Expected: FAIL with `ImportError: cannot import name 'FULL_REVIEW_SUBJECTS'`.

- [ ] **Step 3: Model column**

In `FinalExam`, after `ingest_warnings`, add:

```python
    # Question ids drawn for the light-review spot check (see final_exam_publish).
    # Nullable so _sync_missing_columns can add it; None reads as "not drawn".
    review_sample: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=list)
```

- [ ] **Step 4: Publish rules**

In `backend/app/services/final_exam_publish.py`:
- add `import random`, `import re`, and `from datetime import datetime, timezone`;
- extend the models import with `FinalExamQuestionReport`;
- add, above `publish_exam`:

```python
# Light review (spec «تصمیم‌های محصول»): language subjects and anything the
# ingest warned about get a full read; everything else rides on a random sample.
FULL_REVIEW_SUBJECTS = frozenset({"farsi", "arabic", "english"})
_LABELED_WARNING = re.compile(r"^(?:سؤال|پاسخ)\s+(\S+?)\s*:")
_PAGE_WARNING = re.compile(r"صفحهٔ")


def full_review_ids(exam: FinalExam) -> set[str]:
    questions = list(exam.questions)
    if exam.subject in FULL_REVIEW_SUBJECTS:
        return {q.id for q in questions}
    labels = set()
    for warning in exam.ingest_warnings or []:
        if _PAGE_WARNING.search(warning):          # a lost page: any question may be broken
            return {q.id for q in questions}
        m = _LABELED_WARNING.match(warning.strip())
        if m:
            labels.add(m.group(1))
    return {q.id for q in questions if q.label in labels}


def draw_review_sample(exam: FinalExam, rng=random) -> list[str]:
    full = full_review_ids(exam)
    rest = [q for q in exam.questions if q.id not in full]
    k = min(len(rest), max(3, math.ceil(0.2 * len(rest))))
    return [q.id for q in rng.sample(rest, k)]


def resolve_question_reports(db: Session, question) -> int:
    reports = db.query(FinalExamQuestionReport).filter(
        FinalExamQuestionReport.question_id == question.id,
        FinalExamQuestionReport.resolved_at.is_(None)).all()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for r in reports:
        r.resolved_at = now
    question.hidden_at = None
    db.commit()
    return len(reports)
```

In `publish_exam`, replace the two `pending` lines with:

```python
    full = full_review_ids(exam)
    sample = set(exam.review_sample or [])
    unread_rest = [q for q in questions if q.id not in full and q.review_status != "approved"]
    if unread_rest and not sample:
        raise PublishError("نمونهٔ تصادفی بازبینی هنوز انتخاب نشده است؛ "
                           "اول «انتخاب نمونهٔ بازبینی» را بزن.")
    pending = [q.label for q in questions
               if (q.id in full or q.id in sample) and q.review_status != "approved"]
    if pending:
        raise PublishError("این سؤال‌ها هنوز تأیید نشده‌اند: " + "، ".join(pending))
```

Update the module docstring's first paragraph so it no longer says publishing "refuses anything not fully reviewed". Make it say that publishing requires every full-review question and every sampled question to be approved.

- [ ] **Step 5: Preview badges**

In `backend/app/admin/final_exam_preview.py` `render_exam_preview`, compute these sets before `data = [...]`:

```python
    full = full_review_ids(exam)
    sample = set(exam.review_sample or [])
```

Import `full_review_ids` lazily inside the function (`from backend.app.services.final_exam_publish import full_review_ids`). This avoids an import cycle, because `final_exam_publish` imports the service module.

Add these three keys to each data dict:

```python
        "fullReview": q.id in full, "sampled": q.id in sample, "hidden": q.hidden_at is not None,
```

In the template's `<h3>` line, after the status span, add:

```
${q.fullReview ? '<span class="draft">بازبینی کامل</span>' : ''}${q.sampled ? '<span class="draft">نمونه</span>' : ''}${q.hidden ? '<span class="draft">پنهان (گزارش)</span>' : ''}
```

- [ ] **Step 6: Admin actions and the reports view**

In `backend/app/admin/views.py`:
- import `draw_review_sample` and `resolve_question_reports` from `final_exam_publish`.
- In `FinalExamView`, change `actions` to `["sample", "publish", "archive", "restore", "delete"]` and add:

```python
    @action(name="sample", text="انتخاب نمونهٔ بازبینی",
            confirmation="برای امتحان‌های انتخاب‌شده نمونهٔ تصادفی بازبینی انتخاب شود؟",
            submit_btn_text="انتخاب")
    async def sample_action(self, request: Request, pks) -> str:
        self._guard(request)
        session = request.state.session
        lines = []
        for pk in pks:
            exam = session.get(final_exam.FinalExam, pk)
            if exam is None or exam.status != "draft":
                continue
            exam.review_sample = draw_review_sample(exam)
            labels = [q.label for q in exam.questions if q.id in exam.review_sample]
            lines.append(f"{exam.title_fa} {exam.session_label}: سؤال‌های {'، '.join(labels)}")
            audit.record(request, "sample", view_identity=self.key, tier=self.tier, row_pk=pk)
        session.commit()
        return " | ".join(lines) or "هیچ پیش‌نویسی انتخاب نشد."
```

- In `FinalExamQuestionView`:
  - add `"hidden_at"` to `fields` after `"review_status"`, and to `exclude_fields_from_edit`;
  - change `actions` to `["approve", "resolve_reports"]`;
  - add:

```python
    @action(name="resolve_reports", text="رفع گزارش‌ها و نمایش دوباره",
            confirmation="گزارش‌های این سؤال‌ها بسته و سؤال‌ها دوباره نمایش داده شوند؟",
            submit_btn_text="انجام")
    async def resolve_reports_action(self, request: Request, pks) -> str:
        if not can_write(self._role(request), self.tier):
            raise ActionFailed("اجازهٔ این کار را ندارید.")
        session = request.state.session
        total = 0
        for pk in pks:
            q = session.get(final_exam.FinalExamQuestion, pk)
            if q is not None:
                total += resolve_question_reports(session, q)
        audit.record(request, "resolve_reports", view_identity=self.key, tier=self.tier,
                     row_pk=",".join(str(p) for p in pks)[:64])
        return f"{total} گزارش بسته شد."
```

- Add this view class after `FinalExamQuestionView`:

```python
class FinalExamReportView(BaseView):
    """Learners' «گزارش اشتباه» reports. Read-only: staff fix the question in
    «سؤال‌ها» and close its reports there with «رفع گزارش‌ها»."""
    fields = ["id", "question_id", EnumField("reason", choices=(
                  ("text", "متن سؤال"), ("answer", "پاسخ"), ("score", "بارم"),
                  ("figure", "شکل"), ("other", "سایر"))),
              "note", "created_at", "resolved_at"]
    sortable_fields = ["created_at", "resolved_at"]
    searchable_fields = ["question_id"]

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False
```

  Do NOT show `user_id`. The CURRICULUM tier carries no learner identity.

- In `build_views()`, inside the «امتحان نهایی» DropDown, add after the questions view:

```python
            FinalExamReportView(final_exam.FinalExamQuestionReport, menu_label="گزارش‌های اشتباه",
                                display_name="گزارش", tier=Tier.CURRICULUM),
```

- Add `COLUMN_LABELS` entries if missing: `"hidden_at": "پنهان از"`, `"reason": "نوع گزارش"`, `"note": "توضیح"`, `"resolved_at": "رفع‌شده در"`, `"question_id": "سؤال"`, `"review_sample": "نمونهٔ بازبینی"`. Keep any existing label for a key that is already there.
- Update `test_views_are_registered_on_the_curriculum_tier`: it should expect 3 views (add `FinalExamReportView` to its `isinstance` tuple and the import).

- [ ] **Step 7: Run the tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_admin.py backend/tests/test_admin_panel.py -q`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add backend/app/models/final_exam.py backend/app/services/final_exam_publish.py backend/app/admin/final_exam_preview.py backend/app/admin/views.py backend/tests/test_final_exam_admin.py
git commit -m "feat(final-exam): light-review publishing and report handling in the admin panel"
```

---

### Task 6: Frontend API and mappers for free pick, chapter lock, reports

**Files:**
- Modify: `front/curve/src/shared/api/finalExamApi.ts`
- Modify: `front/curve/src/shared/api/finalExamMappers.ts`
- Modify: `front/curve/scripts/api-mapping-check.ts`

**Interfaces:**
- Consumes: the Task 3/4 HTTP shapes.
- Produces:
  - `CatalogExam.isFreePick`
  - `CatalogSubject.freePickExamId | canPickFree | chaptersLocked`
  - `AttemptQuestion.underReview`
  - `pickFreeExam(examId): Promise<{subject: string; examId: string}>`
  - `ReportReason`
  - `reportQuestion(attemptId, questionId, reason, note?): Promise<{reported: boolean; alreadyReported: boolean}>`
  - `REPORT_REASON_LABELS`
  - `examBadge` now returns `'free' | 'pick' | 'locked' | 'open'`

- [ ] **Step 1: Write the failing checks**

In `scripts/api-mapping-check.ts`, extend the `finalExamMappers` import with `REPORT_REASON_LABELS`, then add before the final `console.log`:

```ts
check('final exam: badge shows the free pick', () => {
  const base = { isFree: false, locked: false, isFreePick: false } as Parameters<typeof examBadge>[0]
  assert.equal(examBadge({ ...base, isFreePick: true }), 'pick')
  assert.equal(examBadge({ ...base, isFree: true }), 'free')
  assert.equal(examBadge({ ...base, locked: true }), 'locked')
})

check('final exam: report reasons are labelled in Persian', () => {
  assert.deepEqual(Object.keys(REPORT_REASON_LABELS), ['text', 'answer', 'score', 'figure', 'other'])
  assert.equal(REPORT_REASON_LABELS.answer, 'پاسخ رسمی اشتباه است')
})
```

The existing `final exam: card badge` check passes objects without `isFreePick`. Add `isFreePick: false` to that check's base object so it type-checks.

- [ ] **Step 2: Run to verify it fails**

Run: `cd front/curve && node scripts/api-mapping-check.ts`
Expected: FAIL. `REPORT_REASON_LABELS` is not exported.

- [ ] **Step 3: Implement**

In `finalExamApi.ts`:
- add `isFreePick: boolean` to `CatalogExam`;
- add `freePickExamId: string | null`, `canPickFree: boolean` and `chaptersLocked: boolean` to `CatalogSubject`;
- add `underReview: boolean` to `AttemptQuestion`;
- append:

```ts
export type ReportReason = 'text' | 'answer' | 'score' | 'figure' | 'other'

/** Choose this exam as the learner's one free exam for its subject (permanent). */
export const pickFreeExam = (examId: string) =>
  apiFetch<{ subject: string; examId: string }>(`${P}/${examId}/free-pick`, {
    method: 'POST', headers: authHeader(),
  })

export const reportQuestion = (attemptId: string, questionId: string, reason: ReportReason, note = '') =>
  apiFetch<{ reported: boolean; alreadyReported: boolean }>(
    `${P}/attempts/${attemptId}/questions/${questionId}/report`, {
      method: 'POST', body: JSON.stringify({ reason, note }), headers: authHeader(),
    })
```

In `finalExamMappers.ts`, extend the type import with `ReportReason` and replace `examBadge` with:

```ts
export function examBadge(e: Pick<CatalogExam, 'isFree' | 'locked' | 'isFreePick'>): 'free' | 'pick' | 'locked' | 'open' {
  if (e.isFree) return 'free'
  if (e.isFreePick) return 'pick'
  return e.locked ? 'locked' : 'open'
}

export const REPORT_REASON_LABELS: Record<ReportReason, string> = {
  text: 'متن سؤال اشتباه است',
  answer: 'پاسخ رسمی اشتباه است',
  score: 'بارم اشتباه است',
  figure: 'شکل مشکل دارد',
  other: 'مشکل دیگر',
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd front/curve && node scripts/api-mapping-check.ts && ./node_modules/.bin/tsc -b`
Expected: PASS. tsc may flag `examBadge` call sites in `FinalExamsPage.tsx` until Task 7; if so, leave them for Task 7 and commit with only the check-script and API files type-clean. If tsc fails only in the page, run `node scripts/api-mapping-check.ts` alone for this commit.

- [ ] **Step 5: Commit**

```bash
git add front/curve/src/shared/api/finalExamApi.ts front/curve/src/shared/api/finalExamMappers.ts front/curve/scripts/api-mapping-check.ts
git commit -m "feat(final-exam): frontend API for free pick, chapter lock and reports"
```

---

### Task 7: Frontend UI: free-pick dialog, chapter lock, report sheet

**Files:**
- Create: `front/curve/src/pages/FinalExams/components/FreePickDialog.tsx`
- Create: `front/curve/src/pages/FinalExams/components/ReportSheet.tsx`
- Modify: `front/curve/src/pages/FinalExams/FinalExamsPage.tsx`
- Modify: `front/curve/src/pages/FinalExams/components/QuestionCard.tsx`
- Modify: `front/curve/src/pages/FinalExams/FinalExamAttemptPage.tsx` (pass `attemptId` to `QuestionCard`)

**Interfaces:**
- Consumes: everything from Task 6.
- Produces: no new exports beyond the two components.

There is no component test runner; verify with tsc, oxlint, the audits and a browser check (Step 6).

- [ ] **Step 1: Free-pick dialog**

```tsx
// front/curve/src/pages/FinalExams/components/FreePickDialog.tsx
import { Box, Button, Dialog, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'

/** Confirms the learner's one free exam for a subject — the choice is permanent. */
export function FreePickDialog({ open, subjectTitle, sessionLabel, busy, onConfirm, onClose }: {
  open: boolean; subjectTitle: string; sessionLabel: string; busy: boolean
  onConfirm: () => void; onClose: () => void
}) {
  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="xs">
      <Box sx={{ p: '20px' }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, color: tokens.fg }}>
          امتحان رایگان {subjectTitle}
        </Typography>
        <Typography sx={{ fontSize: 13.5, color: tokens.muted, mt: '8px', lineHeight: 1.9 }}>
          از هر درس یک امتحان را رایگان می‌توانی باز کنی. «{sessionLabel}» امتحان رایگانِ {subjectTitle} تو شود؟
          این انتخاب بعداً عوض نمی‌شود.
        </Typography>
        <Box sx={{ display: 'flex', gap: '8px', mt: '18px' }}>
          <Button fullWidth variant="contained" disabled={busy} onClick={onConfirm}>بله، همین را باز کن</Button>
          <Button fullWidth variant="outlined" disabled={busy} onClick={onClose}>فعلاً نه</Button>
        </Box>
      </Box>
    </Dialog>
  )
}
```

- [ ] **Step 2: Report sheet**

```tsx
// front/curve/src/pages/FinalExams/components/ReportSheet.tsx
import { useState } from 'react'
import { Box, Button, Dialog, TextField, Typography } from '@mui/material'
import type { ReportReason } from '../../../shared/api/finalExamApi'
import { REPORT_REASON_LABELS } from '../../../shared/api/finalExamMappers'
import { tokens } from '../../../theme/tokens'

const REASONS = Object.keys(REPORT_REASON_LABELS) as ReportReason[]

export function ReportSheet({ open, busy, onSubmit, onClose }: {
  open: boolean; busy: boolean
  onSubmit: (reason: ReportReason, note: string) => void; onClose: () => void
}) {
  const [reason, setReason] = useState<ReportReason | null>(null)
  const [note, setNote] = useState('')
  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="xs">
      <Box sx={{ p: '20px' }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, color: tokens.fg }}>گزارش اشتباه</Typography>
        <Box role="radiogroup" aria-label="نوع اشتباه" sx={{ display: 'grid', gap: '8px', mt: '14px' }}>
          {REASONS.map((r) => (
            <Button key={r} role="radio" aria-checked={reason === r}
              variant={reason === r ? 'contained' : 'outlined'} onClick={() => setReason(r)}>
              {REPORT_REASON_LABELS[r]}
            </Button>
          ))}
        </Box>
        <TextField fullWidth multiline minRows={2} sx={{ mt: '12px' }} value={note}
          onChange={(e) => setNote(e.target.value.slice(0, 500))} placeholder="توضیح (اختیاری)" />
        <Box sx={{ display: 'flex', gap: '8px', mt: '16px' }}>
          <Button fullWidth variant="contained" disabled={!reason || busy}
            onClick={() => reason && onSubmit(reason, note.trim())}>ارسال</Button>
          <Button fullWidth variant="outlined" disabled={busy} onClick={onClose}>انصراف</Button>
        </Box>
      </Box>
    </Dialog>
  )
}
```

- [ ] **Step 3: Catalog page changes**

In `FinalExamsPage.tsx`:

1. Import `pickFreeExam` and the dialog. Add state for the pending pick:

```tsx
  const [pick, setPick] = useState<{ examId: string; subjectTitle: string; sessionLabel: string } | null>(null)
```

2. Before calling `open(...)` for an exam card, intercept a pickable locked exam:

```tsx
                  onClick={() => (s.canPickFree && e.locked)
                    ? setPick({ examId: e.id, subjectTitle: s.titleFa, sessionLabel: e.sessionLabel })
                    : open(e.id, () => startExamAttempt(e.id))}
```

3. Render the dialog once, just before the closing `</Box>` of the page:

```tsx
      <FreePickDialog open={pick !== null} subjectTitle={pick?.subjectTitle ?? ''}
        sessionLabel={pick?.sessionLabel ?? ''} busy={busy !== null}
        onClose={() => setPick(null)}
        onConfirm={() => {
          const p = pick
          if (!p) return
          setPick(null)
          open(p.examId, async () => { await pickFreeExam(p.examId); return startExamAttempt(p.examId) })
        }} />
```

4. Badges on the exam card:
   - when `badge === 'pick'`, render `<Typography sx={{ fontSize: 11, fontWeight: 800, color: tokens.accent }}>رایگانِ تو</Typography>` in place of the «رایگان» text;
   - under the subject title, when `s.canPickFree`, show a one-line hint: `<Typography sx={{ fontSize: 11.5, color: tokens.muted, mb: '8px' }}>یک امتحان از این درس را رایگان انتخاب کن.</Typography>`.

5. Chapter tab: when `s.chaptersLocked`, render a lock row above the chapter list, then render the list with a lock icon. Tapping still calls `startChapterAttempt`, so the 402 opens the upgrade sheet:

```tsx
            {tab === 'chapters' && s.chaptersLocked && (
              <Typography sx={{ fontSize: 12, color: tokens.muted, mb: '8px' }}>
                تمرین فصلی مخصوص مشترک‌هاست؛ سؤال‌های نهایی هر فصل از همهٔ دوره‌ها کنار هم.
              </Typography>
            )}
```

   Inside each chapter button, when `s.chaptersLocked`, prefix the label with `<AppIcon name="lock" sx={{ '& svg': { width: 14, height: 14 } }} />`.

6. In `open`'s catch: a 409 `FREE_PICK_AVAILABLE` can still happen, for example with a stale catalog. Handle it by opening the dialog. Add this before the 402 check:

```tsx
      if (e instanceof ApiError && e.code === 'FREE_PICK_AVAILABLE') {
        const subj = catalog?.subjects.find((x) => x.exams.some((ex) => ex.id === key))
        const ex = subj?.exams.find((x) => x.id === key)
        if (subj && ex) setPick({ examId: ex.id, subjectTitle: subj.titleFa, sessionLabel: ex.sessionLabel })
        return
      }
```

- [ ] **Step 4: Question card: under review + report button**

In `QuestionCard.tsx`:
- add props `attemptId: string`;
- add local state `const [reporting, setReporting] = useState(false)`, `const [sent, setSent] = useState(false)` and `const [sending, setSending] = useState(false)`;
- import `useState`, `reportQuestion`, `ReportSheet`, `type ReportReason`.

1. At the top of the returned JSX, when `q.underReview`, render only the header and this notice, and return early:

```tsx
  if (q.underReview) {
    return (
      <Box component="article" className="ta-card"
        sx={{ minWidth: 0, p: '14px', mb: '12px', backgroundColor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px` }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>سؤال {toFa(q.label)}</Typography>
        <Typography sx={{ fontSize: 13, color: tokens.muted, mt: '6px' }}>این سؤال به خاطر گزارش اشتباه در حال بررسی است.</Typography>
      </Box>
    )
  }
```

   Put this after the hooks, because React hooks must not be conditional.

2. Under the score picker inside the revealed block, and also under the body when not revealed, add a small text button:

```tsx
      <Button size="small" variant="text" disabled={sent} onClick={() => setReporting(true)}
        sx={{ mt: '6px', color: tokens.muted, fontSize: 12 }}>
        {sent ? 'گزارش ثبت شد؛ ممنون' : 'گزارش اشتباه'}
      </Button>
      <ReportSheet open={reporting} busy={sending} onClose={() => setReporting(false)}
        onSubmit={async (reason: ReportReason, note: string) => {
          setSending(true)
          try { await reportQuestion(attemptId, q.id, reason, note); setSent(true); setReporting(false) }
          catch { /* the global client already toasts network errors; keep the sheet open */ }
          finally { setSending(false) }
        }} />
```

   Place the button and sheet once, at the bottom of the card, outside the revealed/unrevealed branches.

3. In `FinalExamAttemptPage.tsx`, pass `attemptId={attempt.id}` to every `<QuestionCard>`.

- [ ] **Step 5: Static checks**

Run: `cd front/curve && ./node_modules/.bin/tsc -b && ./node_modules/.bin/oxlint && node scripts/api-mapping-check.ts && node scripts/light-theme-audit.mjs && node scripts/rtl-audit.mjs`
Expected:
- tsc is clean;
- oxlint has no warnings in `src/pages/FinalExams/**`;
- both checks pass;
- `rtl-audit` may still fail on pre-existing files, but must show **zero hits** in `src/pages/FinalExams/**`.

- [ ] **Step 6: Browser check**

With the backend running (`FINAL_EXAM_ENABLED=true`, `OTP_SENDER=dev_log`, `OTP_DEV_MODE=true`), a free user and at least two published exams of one subject:
1. Tap a locked exam: the dialog appears. Confirm it: the exam opens.
2. Back in the catalog, that exam shows «رایگانِ تو» and the others stay locked. Tapping one opens the upgrade sheet (402).
3. The chapter tab shows the lock hint. Tapping a chapter opens the upgrade sheet.
4. In an attempt, «گزارش اشتباه»: pick a reason, send it, and the button turns into «گزارش ثبت شد».
5. At 375px wide there is no horizontal scroll.

- [ ] **Step 7: Commit**

```bash
git add front/curve/src/pages/FinalExams
git commit -m "feat(final-exam): free-pick dialog, chapter lock and report-a-mistake UI"
```

---

### Task 8: Rename «همدرس» → «پاندرابات» in every user/staff-visible string

**Files** (each is a string change only; no identifiers change):
- `front/curve/src/shared/hooks/useDocumentTitle.ts:3`: `const APP_NAME = 'پاندرابات'`
- `front/curve/src/pages/Home/HomePage.tsx:51`: «با پاندرابات صحبت کن تا اولین نقشهٔ راه یادگیری‌ات را از روی کتاب بسازد.»
- `front/curve/src/pages/Result/ResultPage.tsx:83`: `پاندرابات`
- `front/curve/src/pages/RoadmapDetail/RoadmapDetailPage.tsx:187` and `front/curve/src/pages/Lesson/LessonPage.tsx:381`: «پرسش از پاندرابات»
- `front/curve/src/pages/Tutor/TutorPage.tsx:116`: `useDocumentTitle('پاندرابات')`
- `front/curve/index.html:20`: `content="پاندرابات"`
- `front/curve/vite.config.ts:54-55`: `name: 'پاندرابات — دستیار آموزشی'`, `short_name: 'پاندرابات'`
- `backend/app/admin/__init__.py:49`: `title="پنل مدیریت پاندرابات"`
- `backend/app/admin/views.py`: the DropDown label `"همدرس"` becomes `"پاندرابات"`
- `backend/app/services/billing/features.py:26`: `TUTOR_MESSAGE: "گفتگو با پاندرابات"`
- `backend/app/services/billing/gateways.py:188`: `"description": "اشتراک پاندرابات"`
- Tests that assert the old strings: `backend/tests/test_admin_panel.py:142` and `front/curve/scripts/api-mapping-check.ts:420,512-524`. Replace «همدرس» with «پاندرابات» in the expected values.

Line numbers are as of commit `a0585b2`. Re-run the grep below to find the current lines.

- [ ] **Step 1: Find every occurrence**

Run: `grep -rn "همدرس" front/curve/src front/curve/index.html front/curve/vite.config.ts front/curve/scripts backend/app backend/tests ai/config/prompts.yaml`
Expected: exactly the list above. If the grep shows more lines, include them too, but only user/staff-visible strings and the tests that assert them.

- [ ] **Step 2: Replace the strings and update the asserting tests in the same edit**

- [ ] **Step 3: Verify nothing is left**

Run the Step 1 grep again.
Expected: no output.

Run: `venv/bin/python -m pytest backend/tests/test_admin_panel.py backend/tests/test_billing_admin.py -q && (cd front/curve && ./node_modules/.bin/tsc -b && node scripts/api-mapping-check.ts)`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add -A front/curve/src front/curve/index.html front/curve/vite.config.ts front/curve/scripts backend/app backend/tests
git commit -m "chore: rename «همدرس» to «پاندرابات» in every visible string"
```

---

### Task 9: Rollout runbook (manual, no code)

These steps change live configuration, so a person runs them. **Do not run them against production without the owner's go-ahead.**

- [ ] **Step 1: Add the entitlement to every paid plan.** In the admin panel go to «اشتراک و پرداخت» → plans. For every non-free, non-archived plan, add `"final_exam.open": {}` (unlimited) to `limits`, or a monthly cap if the owner wants one. Do NOT add it to the free plan: free users get their free pick instead.

- [ ] **Step 1b: Audit admin `is_free` flags.** The spec says the learner's free pick replaces admin-chosen free exams. `is_free=True` now opens an exam for everyone on top of their pick. In the admin panel, filter exams by `is_free` and clear the flag unless the owner wants that exam as a deliberate promo.

- [ ] **Step 2: Give existing subscribers the entitlement.** From web-pwa run `venv/bin/python -m backend.scripts.backfill_final_exam_entitlement` (a dry run, which prints what would change). Read the output, then rerun it with `--apply`.

- [ ] **Step 3: Turn the feature on.** Set `FINAL_EXAM_ENABLED=true` in the backend env and `VITE_FINAL_EXAM_ENABLED=true` in the frontend build, then redeploy.

- [ ] **Step 4: Smoke-test in production** with a free account and a subscribed one:
   - the free account picks one exam per subject, and chapter drill shows the lock;
   - the subscribed account opens any exam and starts chapter drill;
   - a report appears in «گزارش‌های اشتباه».

- [ ] **Step 5: Final verification on the branch before merge.** Run `venv/bin/python -m pytest backend/tests -q` and `cd front/curve && ./node_modules/.bin/tsc -b && ./node_modules/.bin/vite build`. The only acceptable failures are the pre-existing ones that also fail on `develop`; list them in the merge request.
