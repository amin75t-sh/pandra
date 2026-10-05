# Final Exam Bank (core) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A bank of real past Iranian grade-12 final exams (امتحان نهایی) with the official correction guide, a textbook-grounded step-by-step explanation and textbook page refs. Learners take a whole exam against a timer or drill one chapter, reveal answers and self-grade. Free exams are open to everyone; the rest unlock with `final_exam.open`.

**Architecture:**
- **Data:** three new tables in the existing SQLAlchemy DB (`final_exams`, `final_exam_questions`, `final_exam_attempts`).
- **Ingest:** an offline CLI (`backend/scripts/ingest_final_exam.py`) renders the official PDFs to images and reads each page with the existing vision gateway. It matches questions to answers by label, then pulls textbook refs from the guide's own «ص N» citations (RAG only as a fallback) and writes a grounded explanation once per question. Everything is saved as a draft.
- **Review:** staff fix and publish drafts in the existing starlette-admin panel under a new `CURRICULUM` tier.
- **Learner side:** a FastAPI router `/api/final-exams` plus two React pages in `front/curve`.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy 2, starlette-admin 1.0.1, pdfplumber (+Pillow), existing `ai.rag.vision` / `ai.rag.clients.chat` / `ai.rag.retrieve` / Chroma store. React 19 + MUI + react-markdown + rehype-katex.

**Spec:** `docs/superpowers/specs/2026-10-06-final-exam-bank-design.md`

## Global Constraints

- **Running backend tests:** `venv/bin/python -m pytest …` from `web-pwa/`. `venv/bin/pytest` has a stale shebang, so do not use it.
- **Known baseline failure:** before this work starts, `test_billing_route_coverage.py::test_no_admin_routes_exist_unclassified` already fails, because the local `.env` mounts the admin panel. It is not ours; do not "fix" it, just keep it from getting worse.
- **No Alembic:** new tables are created by `init_db()` → `Base.metadata.create_all`. Every new model module must be imported in `init_db()`.
- **Learner-facing copy is Persian.** Error codes and identifiers are English.
- **Error format:** errors go through `backend/app/errors.py` (`APIError`, `not_found`, `conflict`, `plan_required`…). Paywall refusals are **402**, never 429.
- **Feature flag:** `FINAL_EXAM_ENABLED` defaults to `False`. While it is off, every `/api/final-exams/*` route returns 404 `FINAL_EXAM_DISABLED`.
- **Self-score rules:** the score must satisfy `0 ≤ score ≤ max_score` and be a multiple of `0.25`.
- **Spec decisions this plan fixes** (Task 9 writes them back into the spec):
  - Exam `track` becomes **`tracks` (JSON list)**. One official paper (e.g. شیمی ۳) serves both ریاضی and تجربی.
  - A **`title_fa`** column (e.g. «شیمی ۳») is added.
  - The ingest CLI lives in **`backend/scripts/`**, not `ai/cli/`, because it writes to the backend DB and `ai/` must not import `backend/`.
  - A new admin **Tier `CURRICULUM`** is added. OWNER and CONTENT can write it; nobody else can read it. Exam content is curriculum, not learner data, and the existing tiers had no writer for it.
  - The home entry point is a **card** under `DailyChallengeCard`, not a third `QuickTileGrid` tile. The grid is a fixed 2-column Figma layout.
  - Figure images are fetched **with the bearer token as a blob**, because `<img src>` cannot send `Authorization`.
- **Data on disk:** PDFs live under `ai/books/final_exams/` (gitignored). Figures go to `FINAL_EXAM_FIGURES_DIR`, which defaults to `<OUTPUT_DIR>/final_exam_figures/<exam_id>/q<position>-<n>.png`.
- **`.md` files are gitignored** (`**/*.md`). Commit docs with `git add -f`.

## Review Focus

These failure modes are implied by the spec but not exercised by any spec-listed test. Each one has a pinning test in the task named.

1. **Persian vs Latin digits in labels and scores.** The vision model may return «۳» for a question and «3» for its answer, or «۱/۷۵» for a score. They must still match, and the score must parse to 1.75. Pinned in Task 5.
2. **Server timestamps without a timezone.** SQLite returns naive UTC, so `startedAt` arrives without `Z`. `Date.parse` would read it as Tehran local time and the countdown would be off by 3½ hours. The client must treat a bare timestamp as UTC. Pinned in Task 7.
3. **Path traversal on figures.** `GET /figures/{exam_id}/{name}` with `..%2F` or a non-UUID id must 404 and never read outside the figures dir. Pinned in Task 2 (service) and Task 3 (HTTP).
4. **An attempt is a snapshot.** A learner mid-attempt keeps reading their questions, revealing and scoring, even after the exam is archived or flipped to paid. Pinned in Task 2.
5. **Score step validation with floats.** 0.75 and 1.25 must pass; 1.1, −0.25 and anything above max must fail. Floating-point error (`0.1+0.2` style) must not cause a false rejection. Pinned in Task 2.

---

### Task 1: Models, feature key, config flag

**Files:**
- Create: `backend/app/models/final_exam.py`
- Modify: `backend/app/services/billing/features.py`
- Modify: `backend/app/config.py` (near the daily-challenge settings, around line 80)
- Modify: `backend/app/database.py` (`init_db()`, the list of model imports, around line 146)
- Test: `backend/tests/test_final_exam_models.py`

**Interfaces:**
- Produces:
  - `FinalExam`, `FinalExamQuestion`, `FinalExamAttempt` (SQLAlchemy). `FinalExam.questions` is a relationship ordered by `position` with `cascade="all, delete-orphan"`.
  - Constants `EXAM_STATUSES`, `REVIEW_STATUSES`, `TRACKS`, `ATTEMPT_MODES`.
  - `features.FINAL_EXAM_OPEN == "final_exam.open"`.
  - `settings.FINAL_EXAM_ENABLED: bool`, `settings.FINAL_EXAM_CHAPTER_MAX_QUESTIONS: int`, `settings.FINAL_EXAM_FIGURES_DIR: str`.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_final_exam_models.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Schema-level checks for the final exam bank tables."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401  users table for the attempt FK
from backend.app.models.final_exam import FinalExam, FinalExamAttempt, FinalExamQuestion
from backend.app.services.billing.features import (
    FEATURE_KEYS, FEATURE_LABELS_FA, FINAL_EXAM_OPEN)


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_exam_defaults_and_questions_cascade_with_the_exam():
    db = _session()
    exam = FinalExam(subject="chemistry", title_fa="شیمی ۳", tracks=["riazi", "tajrobi"],
                     session_label="خرداد ۱۴۰۳", year=1403)
    exam.questions.append(FinalExamQuestion(position=1, label="1", body_md="x", max_score=1.75))
    db.add(exam)
    db.commit()

    assert exam.status == "draft"
    assert exam.is_free is False
    assert exam.grade == 12
    assert exam.total_score == 20.0
    assert exam.duration_minutes == 120
    assert exam.ingest_warnings == []
    q = exam.questions[0]
    assert q.review_status == "draft"
    assert q.figures == [] and q.textbook_refs == []
    assert q.official_answer_md == "" and q.explanation_md is None

    db.delete(exam)
    db.commit()
    assert db.query(FinalExamQuestion).count() == 0


def test_attempt_defaults():
    db = _session()
    attempt = FinalExamAttempt(user_id="u1", mode="exam", question_ids=["q1"])
    db.add(attempt)
    db.commit()
    assert attempt.revealed == [] and attempt.self_scores == {}
    assert attempt.total_score == 0.0
    assert attempt.started_at is not None
    assert attempt.finished_at is None and attempt.graded_at is None


def test_final_exam_feature_key_is_registered():
    assert FINAL_EXAM_OPEN == "final_exam.open"
    assert FINAL_EXAM_OPEN in FEATURE_KEYS
    assert FEATURE_LABELS_FA[FINAL_EXAM_OPEN] == "امتحان‌های نهایی"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_models.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'backend.app.models.final_exam'`

- [ ] **Step 3: Write the models**

```python
# backend/app/models/final_exam.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for the final exam bank
(docs/superpowers/specs/2026-10-06-final-exam-bank-design.md).

An exam is one official paper; its questions carry the official answer, a
reviewed explanation and textbook refs. An attempt is a learner's snapshot of a
question list — whatever it was started with stays readable even if the exam is
later archived or made paid (see FinalExamService).
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base

EXAM_STATUSES = ("draft", "published", "archived")
REVIEW_STATUSES = ("draft", "approved")
TRACKS = ("riazi", "tajrobi", "ensani", "common")
ATTEMPT_MODES = ("exam", "chapter")


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class FinalExam(Base):
    __tablename__ = "final_exams"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Same key as ai/config/subjects.py `subject_en` (chemistry, physics, …) so
    # ingest can find the textbook; subjects with no book still ingest, unreffed.
    subject: Mapped[str] = mapped_column(String(40), index=True)
    title_fa: Mapped[str] = mapped_column(String(80))
    grade: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    # One paper can serve several tracks (شیمی ۳ is the same for riazi and tajrobi).
    tracks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    session_label: Mapped[str] = mapped_column(String(40))
    year: Mapped[int] = mapped_column(Integer)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    total_score: Mapped[float] = mapped_column(Float, default=20.0, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False, index=True)
    is_free: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_questions_pdf: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    source_key_pdf: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    ingest_warnings: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    questions: Mapped[list["FinalExamQuestion"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan",
        order_by="FinalExamQuestion.position")


class FinalExamQuestion(Base):
    __tablename__ = "final_exam_questions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    exam_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("final_exams.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(20))
    body_md: Mapped[str] = mapped_column(Text)
    figures: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    max_score: Mapped[float] = mapped_column(Float)
    official_answer_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    explanation_md: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # [{"book": "شیمی ۳", "grade": 12, "chapter": 2, "page": 40}, ...]
    textbook_refs: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    chapter: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    review_status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False)

    exam: Mapped[FinalExam] = relationship(back_populates="questions")


class FinalExamAttempt(Base):
    __tablename__ = "final_exam_attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(10))
    # No cascade on purpose: a published exam is archived, never deleted.
    exam_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("final_exams.id"), nullable=True, index=True)
    subject: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    chapter: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    question_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    revealed: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    self_scores: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    total_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    graded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
```

- [ ] **Step 4: Register the feature key**

In `backend/app/services/billing/features.py`, add after `DAILY_CHALLENGE = "daily_challenge"`:

```python
FINAL_EXAM_OPEN = "final_exam.open"
```

Add `FINAL_EXAM_OPEN,` to the `FEATURE_KEYS` frozenset. Then add this entry to `FEATURE_LABELS_FA`:

```python
    FINAL_EXAM_OPEN: "امتحان‌های نهایی",
```

- [ ] **Step 5: Config and `init_db` registration**

In `backend/app/config.py`, directly under `DAILY_CHALLENGE_INTERNAL_TOKEN: str = ""`:

```python
    # final exam bank (docs/superpowers/specs/2026-10-06-final-exam-bank-design.md)
    FINAL_EXAM_ENABLED: bool = False        # off until the first exams are reviewed
    FINAL_EXAM_CHAPTER_MAX_QUESTIONS: int = 30
    FINAL_EXAM_FIGURES_DIR: str = ""        # empty -> <OUTPUT_DIR>/final_exam_figures
```

In `backend/app/database.py` `init_db()`, after the `app_release` import line:

```python
    import backend.app.models.final_exam  # noqa: F401  final exam bank
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_models.py backend/tests/test_billing_admin.py -v`
Expected: all PASS. `test_billing_admin.py` is included because `PlanView.validate_limits` reads `FEATURE_KEYS`.

- [ ] **Step 7: Commit**

```bash
git add backend/app/models/final_exam.py backend/app/services/billing/features.py backend/app/config.py backend/app/database.py backend/tests/test_final_exam_models.py
git commit -m "feat(final-exam): models, final_exam.open feature key and flag"
```

---

### Task 2: Repository and `FinalExamService` (access, attempts, reveal, scores)

**Files:**
- Create: `backend/app/repositories/final_exam_repository.py`
- Create: `backend/app/services/final_exam_service.py`
- Test: `backend/tests/test_final_exam_service.py`

**Interfaces:**
- Consumes (Task 1):
  - the models
  - `FINAL_EXAM_OPEN`
  - `settings.FINAL_EXAM_CHAPTER_MAX_QUESTIONS` and `settings.FINAL_EXAM_FIGURES_DIR`
- Produces:
  - `FinalExamService(db, entitlements=None)`, with these methods:
    - `.catalog(user_id: str, track: str | None) -> dict`
    - `.start_exam(user_id, exam_id) -> dict`
    - `.start_chapter(user_id, subject: str, chapter: int) -> dict`
    - `.get(user_id, attempt_id) -> dict`
    - `.finish(user_id, attempt_id) -> dict`
    - `.reveal(user_id, attempt_id, question_id) -> dict`
    - `.set_scores(user_id, attempt_id, scores: dict[str, float]) -> dict`
    - `.figure_path(user_id, exam_id, name) -> str`
  - Module functions: `figures_dir() -> str`, `figure_url(exam_id, name) -> str`, `is_valid_score(score, max_score) -> bool`.
  - **Attempt dict keys (camelCase):**
    - `id`, `mode`, `examId`, `titleFa`, `sessionLabel`, `subject`, `chapter`, `durationMinutes`
    - `startedAt`, `finishedAt`, `gradedAt`, `totalScore`, `maxTotal`
    - `questions[]`, each with `id`, `label`, `bodyMd`, `figures`, `maxScore`, `revealed`, `selfScore`, `answer`
    - `answer` is `null` until revealed. Once revealed it has `officialAnswerMd`, `explanationMd`, `textbookRefs`.
  - **Catalog dict:** `{"subjects": [{"subject", "titleFa", "exams": [...], "chapters": [...]}]}`
    - Each exam: `id`, `sessionLabel`, `year`, `durationMinutes`, `totalScore`, `questionCount`, `isFree`, `locked`, `tracks`, `lastAttempt`.
    - `lastAttempt` is `{"id", "totalScore", "gradedAt"}` or `None`.
    - Each chapter: `{"chapter": int, "questionCount": int}`.
  - **Error codes:**
    - 404: `EXAM_NOT_FOUND`, `ATTEMPT_NOT_FOUND`, `QUESTION_NOT_IN_ATTEMPT`, `CHAPTER_EMPTY`, `FIGURE_NOT_FOUND`
    - 409: `NOT_EXAM_MODE`, `EXAM_NOT_FINISHED`, `ANSWER_NOT_REVEALED`
    - 422: `INVALID_SCORE`
    - 402: `PLAN_REQUIRED` / `QUOTA_EXCEEDED`, both from `EntitlementService`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_final_exam_service.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Service-level rules for the final exam bank: who may open what, what one
open costs, and what an attempt lets a learner see and score."""
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base
from backend.app.errors import APIError
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import Plan, Subscription
from backend.app.models.final_exam import FinalExam, FinalExamQuestion
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.final_exam_service import FinalExamService, is_valid_score

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(Plan(id="free", key="free", title_fa="رایگان", is_free=True, limits={}))
    pro_limits = {"final_exam.open": {"monthly": 2}}
    s.add(Plan(id="pro", key="pro", title_fa="ویژه", is_free=False, limits=pro_limits))
    s.add(Subscription(user_id="paid", plan_id="pro", status="active",
                       ends_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30),
                       plan_key_snapshot="pro", limits_snapshot=pro_limits))
    s.commit()
    yield s
    s.close()


def _exam(db, *, is_free=False, status="published", subject="chemistry", year=1403,
          n=2, chapter=1, tracks=("riazi", "tajrobi"), session=None):
    exam = FinalExam(subject=subject, title_fa="شیمی ۳", tracks=list(tracks),
                     session_label=session or f"خرداد {year}", year=year,
                     status=status, is_free=is_free)
    for i in range(n):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md=f"سؤال {i + 1}", max_score=1.25,
            official_answer_md=f"پاسخ {i + 1}", explanation_md="توضیح",
            textbook_refs=[{"book": "شیمی ۳", "grade": 12, "chapter": chapter, "page": 40}],
            chapter=chapter, review_status="approved"))
    db.add(exam)
    db.commit()
    return exam


def _used(db, user):
    return BillingRepository(db).used(user, "final_exam.open", windows.tehran_today())[1]


# ---- scores ---------------------------------------------------------------
@pytest.mark.parametrize("score,ok", [
    (0, True), (0.25, True), (0.75, True), (1.25, True), (0.1 + 0.2 + 0.45, True),
    (1.1, False), (-0.25, False), (1.5, False)])
def test_is_valid_score(score, ok):
    assert is_valid_score(score, 1.25) is ok


# ---- opening exams --------------------------------------------------------
def test_free_exam_opens_for_a_free_user_without_charging(db):
    exam = _exam(db, is_free=True)
    view = FinalExamService(db).start_exam("u1", exam.id)
    assert [q["label"] for q in view["questions"]] == ["1", "2"]
    assert all(q["answer"] is None for q in view["questions"])
    assert _used(db, "u1") == 0


def test_paid_exam_refuses_a_free_user_with_402(db):
    exam = _exam(db)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_exam("u1", exam.id)
    assert e.value.status_code == 402 and e.value.code == "PLAN_REQUIRED"


def test_paid_exam_charges_once_per_exam(db):
    exam = _exam(db)
    svc = FinalExamService(db)
    svc.start_exam("paid", exam.id)
    svc.start_exam("paid", exam.id)
    assert _used(db, "paid") == 1


def test_spent_quota_blocks_a_new_exam_but_not_a_reopen(db):
    a, b, c = (_exam(db, year=y) for y in (1401, 1402, 1403))
    svc = FinalExamService(db)
    svc.start_exam("paid", a.id)
    svc.start_exam("paid", b.id)
    with pytest.raises(APIError) as e:
        svc.start_exam("paid", c.id)
    assert e.value.code == "QUOTA_EXCEEDED"
    svc.start_exam("paid", a.id)   # already paid for — still opens


def test_draft_exam_is_not_found(db):
    exam = _exam(db, is_free=True, status="draft")
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_exam("u1", exam.id)
    assert e.value.code == "EXAM_NOT_FOUND"


# ---- catalog ---------------------------------------------------------------
def test_catalog_marks_paid_exams_locked_and_never_leaks_question_text(db):
    _exam(db, is_free=True, year=1402)
    _exam(db, year=1403)
    cat = FinalExamService(db).catalog("u1", None)
    exams = cat["subjects"][0]["exams"]
    assert [(e["year"], e["isFree"], e["locked"]) for e in exams] == [
        (1403, False, True), (1402, True, False)]
    assert cat["subjects"][0]["chapters"] == [{"chapter": 1, "questionCount": 4}]
    assert "سؤال" not in str(cat)


def test_catalog_filters_by_track(db):
    _exam(db, is_free=True, tracks=("ensani",))
    assert FinalExamService(db).catalog("u1", "riazi") == {"subjects": []}


def test_catalog_shows_last_attempt(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    started = svc.start_exam("u1", exam.id)
    last = svc.catalog("u1", None)["subjects"][0]["exams"][0]["lastAttempt"]
    assert last["id"] == started["id"]


# ---- chapter practice -----------------------------------------------------
def test_chapter_practice_gives_a_free_user_only_free_questions(db):
    free = _exam(db, is_free=True, year=1402)
    _exam(db, year=1403)
    view = FinalExamService(db).start_chapter("u1", "chemistry", 1)
    ids = {q.id for q in free.questions}
    assert {q["id"] for q in view["questions"]} == ids


def test_chapter_practice_402_when_only_paid_questions_exist(db):
    _exam(db)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_chapter("u1", "chemistry", 1)
    assert e.value.status_code == 402


def test_empty_chapter_is_404(db):
    _exam(db, is_free=True, chapter=1)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_chapter("u1", "chemistry", 5)
    assert e.value.code == "CHAPTER_EMPTY"


def test_chapter_practice_never_charges(db):
    _exam(db)
    FinalExamService(db).start_chapter("paid", "chemistry", 1)
    assert _used(db, "paid") == 0


# ---- reveal and score -----------------------------------------------------
def test_reveal_waits_for_finish_in_exam_mode(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    qid = a["questions"][0]["id"]
    with pytest.raises(APIError) as e:
        svc.reveal("u1", a["id"], qid)
    assert e.value.code == "EXAM_NOT_FINISHED"
    svc.finish("u1", a["id"])
    answer = svc.reveal("u1", a["id"], qid)
    assert answer["officialAnswerMd"] == "پاسخ 1"
    assert svc.get("u1", a["id"])["questions"][0]["revealed"] is True


def test_chapter_mode_reveals_immediately_and_cannot_finish(db):
    _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_chapter("u1", "chemistry", 1)
    svc.reveal("u1", a["id"], a["questions"][0]["id"])
    with pytest.raises(APIError) as e:
        svc.finish("u1", a["id"])
    assert e.value.code == "NOT_EXAM_MODE"


def test_reveal_of_a_question_outside_the_attempt_is_404(db):
    exam = _exam(db, is_free=True)
    other = _exam(db, is_free=True, year=1402)
    svc = FinalExamService(db)
    a = svc.start_chapter("u1", "chemistry", 1)
    b = svc.start_exam("u1", exam.id)
    svc.finish("u1", b["id"])
    foreign = other.questions[0].id
    with pytest.raises(APIError) as e:
        svc.reveal("u1", b["id"], foreign)
    assert e.value.code == "QUESTION_NOT_IN_ATTEMPT"
    assert a  # chapter attempt unaffected


def test_another_users_attempt_is_404(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    with pytest.raises(APIError) as e:
        svc.get("u2", a["id"])
    assert e.value.code == "ATTEMPT_NOT_FOUND"


def test_scores_need_a_revealed_answer_and_a_valid_step(db):
    _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_chapter("u1", "chemistry", 1)
    q1 = a["questions"][0]["id"]
    with pytest.raises(APIError) as e:
        svc.set_scores("u1", a["id"], {q1: 1.0})
    assert e.value.code == "ANSWER_NOT_REVEALED"
    svc.reveal("u1", a["id"], q1)
    for bad in (1.1, -0.25, 1.5):
        with pytest.raises(APIError) as e:
            svc.set_scores("u1", a["id"], {q1: bad})
        assert e.value.status_code == 422 and e.value.code == "INVALID_SCORE"


def test_total_and_graded_at_follow_the_scores(db):
    _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_chapter("u1", "chemistry", 1)
    q1, q2 = (q["id"] for q in a["questions"])
    for q in (q1, q2):
        svc.reveal("u1", a["id"], q)
    view = svc.set_scores("u1", a["id"], {q1: 0.75})
    assert view["totalScore"] == 0.75 and view["gradedAt"] is None
    view = svc.set_scores("u1", a["id"], {q2: 1.25})
    assert view["totalScore"] == 2.0 and view["gradedAt"] is not None
    assert view["maxTotal"] == 2.5


# ---- Review Focus 4: an attempt is a snapshot ----------------------------
def test_attempt_survives_archive_and_paywall_change(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    exam.status = "archived"
    exam.is_free = False
    db.commit()
    svc.finish("u1", a["id"])
    qid = a["questions"][0]["id"]
    assert svc.reveal("u1", a["id"], qid)["officialAnswerMd"] == "پاسخ 1"
    assert svc.set_scores("u1", a["id"], {qid: 1.25})["totalScore"] == 1.25


# ---- Review Focus 3: figure paths ----------------------------------------
def test_figure_path_rejects_traversal_and_serves_only_known_files(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    exam = _exam(db, is_free=True)
    os.makedirs(tmp_path / exam.id)
    (tmp_path / exam.id / "q1-1.png").write_bytes(b"png")
    (tmp_path / "secret.png").write_bytes(b"secret")
    svc = FinalExamService(db)
    assert svc.figure_path("u1", exam.id, "q1-1.png").endswith("q1-1.png")
    for exam_id, name in [(exam.id, "../secret.png"), (exam.id, "..%2Fsecret.png"),
                          ("..", "secret.png"), (exam.id, "missing.png")]:
        with pytest.raises(APIError) as e:
            svc.figure_path("u1", exam_id, name)
        assert e.value.code == "FIGURE_NOT_FOUND"


def test_figure_of_a_locked_exam_is_hidden(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    exam = _exam(db)
    os.makedirs(tmp_path / exam.id)
    (tmp_path / exam.id / "q1-1.png").write_bytes(b"png")
    with pytest.raises(APIError) as e:
        FinalExamService(db).figure_path("u1", exam.id, "q1-1.png")
    assert e.value.code == "FIGURE_NOT_FOUND"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'backend.app.services.final_exam_service'`

- [ ] **Step 3: Write the repository**

```python
# backend/app/repositories/final_exam_repository.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DB access for the final exam bank. No rules here — FinalExamService owns them."""
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.final_exam import FinalExam, FinalExamAttempt, FinalExamQuestion


class FinalExamRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- exams and questions ----------------------------------------------
    def published_exams(self) -> list[FinalExam]:
        return list(self.db.execute(
            select(FinalExam).where(FinalExam.status == "published")
            .order_by(FinalExam.year.desc(), FinalExam.session_label)).scalars())

    def get_exam(self, exam_id: str) -> Optional[FinalExam]:
        return self.db.get(FinalExam, exam_id)

    def questions_for_exam(self, exam_id: str) -> list[FinalExamQuestion]:
        return list(self.db.execute(
            select(FinalExamQuestion).where(FinalExamQuestion.exam_id == exam_id)
            .order_by(FinalExamQuestion.position)).scalars())

    def questions_by_ids(self, ids: Iterable[str]) -> dict[str, FinalExamQuestion]:
        ids = list(ids)
        if not ids:
            return {}
        rows = self.db.execute(
            select(FinalExamQuestion).where(FinalExamQuestion.id.in_(ids))).scalars()
        return {q.id: q for q in rows}

    def question_counts(self, exam_ids: list[str]) -> dict[str, int]:
        if not exam_ids:
            return {}
        rows = self.db.execute(
            select(FinalExamQuestion.exam_id, func.count())
            .where(FinalExamQuestion.exam_id.in_(exam_ids))
            .group_by(FinalExamQuestion.exam_id)).all()
        return {exam_id: n for exam_id, n in rows}

    def chapters_for_exams(self, exam_ids: list[str]) -> list[tuple[str, int]]:
        """(exam_id, chapter) per question that has a chapter."""
        if not exam_ids:
            return []
        return [tuple(r) for r in self.db.execute(
            select(FinalExamQuestion.exam_id, FinalExamQuestion.chapter)
            .where(FinalExamQuestion.exam_id.in_(exam_ids),
                   FinalExamQuestion.chapter.is_not(None))).all()]

    def chapter_questions(self, subject: str, chapter: int,
                          exam_ids: Optional[set[str]], limit: int) -> list[FinalExamQuestion]:
        """Published questions of one chapter, newest exam first. `exam_ids`
        None means any published exam; an empty set means none."""
        if exam_ids is not None and not exam_ids:
            return []
        stmt = (select(FinalExamQuestion)
                .join(FinalExam, FinalExam.id == FinalExamQuestion.exam_id)
                .where(FinalExam.status == "published", FinalExam.subject == subject,
                       FinalExamQuestion.chapter == chapter)
                .order_by(FinalExam.year.desc(), FinalExam.session_label,
                          FinalExamQuestion.position))
        if exam_ids is not None:
            stmt = stmt.where(FinalExam.id.in_(exam_ids))
        return list(self.db.execute(stmt.limit(limit)).scalars())

    # ---- attempts ----------------------------------------------------------
    def user_attempts(self, user_id: str) -> list[FinalExamAttempt]:
        return list(self.db.execute(
            select(FinalExamAttempt).where(FinalExamAttempt.user_id == user_id)
            .order_by(FinalExamAttempt.started_at.desc())).scalars())

    def has_exam_attempt(self, user_id: str, exam_id: str) -> bool:
        return self.db.execute(
            select(FinalExamAttempt.id).where(FinalExamAttempt.user_id == user_id,
                                              FinalExamAttempt.exam_id == exam_id)
            .limit(1)).first() is not None

    def user_saw_exam(self, user_id: str, exam_id: str) -> bool:
        """Whether any of the learner's attempts holds a question of this exam —
        the snapshot rule extended to figures."""
        if self.has_exam_attempt(user_id, exam_id):
            return True
        qids = {q.id for q in self.questions_for_exam(exam_id)}
        return any(qids & set(a.question_ids or [])
                   for a in self.user_attempts(user_id) if a.mode == "chapter")

    def get_attempt(self, attempt_id: str, user_id: str) -> Optional[FinalExamAttempt]:
        row = self.db.get(FinalExamAttempt, attempt_id)
        return row if row is not None and row.user_id == user_id else None

    def add(self, obj):
        self.db.add(obj)
        self.db.commit()
        self.db.refresh(obj)
        return obj

    def save(self, obj):
        self.db.commit()
        self.db.refresh(obj)
        return obj

    def delete(self, obj) -> None:
        self.db.delete(obj)
        self.db.commit()
```

- [ ] **Step 4: Write the service**

```python
# backend/app/services/final_exam_service.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Final exam bank (spec: docs/superpowers/specs/2026-10-06-final-exam-bank-design.md).

The access rule, in one place:
  * a free exam is open to everyone;
  * a paid exam needs `final_exam.open`, and the quota is charged ONCE — the
    first time a learner opens that exam; reopening it is free;
  * chapter practice never charges: an entitled learner draws from every
    published exam, anyone else only from free ones.

An attempt is a snapshot. Whatever questions it was started with stay
readable, revealable and scorable even if the exam is later archived, made
paid, or the learner's subscription lapses — they already had it.
"""
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ai.config.paths import OUTPUT_DIR
from backend.app.config import settings
from backend.app.errors import APIError, conflict, not_found
from backend.app.models.final_exam import FinalExamAttempt, FinalExamQuestion
from backend.app.repositories.final_exam_repository import FinalExamRepository
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing.features import FINAL_EXAM_OPEN

SCORE_STEP = 0.25
_EXAM_ID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
_FIGURE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\.png$")


def figures_dir() -> str:
    return settings.FINAL_EXAM_FIGURES_DIR or os.path.join(OUTPUT_DIR, "final_exam_figures")


def figure_url(exam_id: str, name: str) -> str:
    return f"/api/final-exams/figures/{exam_id}/{name}"


def is_valid_score(score: float, max_score: float) -> bool:
    if score < 0 or score > max_score + 1e-9:
        return False
    steps = score / SCORE_STEP
    return abs(steps - round(steps)) < 1e-6


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _answer(q: FinalExamQuestion) -> dict:
    return {"officialAnswerMd": q.official_answer_md,
            "explanationMd": q.explanation_md,
            "textbookRefs": list(q.textbook_refs or [])}


class FinalExamService:
    def __init__(self, db: Session, entitlements: Optional[EntitlementService] = None):
        self.db = db
        self.repo = FinalExamRepository(db)
        self.ent = entitlements or EntitlementService(db)

    # ---- access -------------------------------------------------------------
    def _entitled(self, user_id: str) -> bool:
        try:
            self.ent.check(user_id, FINAL_EXAM_OPEN)
            return True
        except APIError as exc:
            if exc.status_code == 402:
                return False
            raise

    # ---- catalog ------------------------------------------------------------
    def catalog(self, user_id: str, track: Optional[str]) -> dict:
        exams = [e for e in self.repo.published_exams()
                 if not track or track in (e.tracks or []) or "common" in (e.tracks or [])]
        entitled = self._entitled(user_id)
        latest: dict[str, FinalExamAttempt] = {}
        for a in self.repo.user_attempts(user_id):          # newest first
            if a.exam_id and a.exam_id not in latest:
                latest[a.exam_id] = a
        by_id = {e.id: e for e in exams}
        counts = self.repo.question_counts(list(by_id))
        chapters: dict[str, Counter] = defaultdict(Counter)
        for exam_id, chapter in self.repo.chapters_for_exams(list(by_id)):
            chapters[by_id[exam_id].subject][chapter] += 1

        subjects: dict[str, dict] = {}
        for e in exams:
            s = subjects.setdefault(e.subject, {"subject": e.subject, "titleFa": e.title_fa,
                                                "exams": [], "chapters": []})
            a = latest.get(e.id)
            s["exams"].append({
                "id": e.id, "sessionLabel": e.session_label, "year": e.year,
                "durationMinutes": e.duration_minutes, "totalScore": e.total_score,
                "questionCount": counts.get(e.id, 0), "isFree": e.is_free,
                "locked": not (e.is_free or entitled or a is not None),
                "tracks": list(e.tracks or []),
                "lastAttempt": None if a is None else {
                    "id": a.id, "totalScore": a.total_score, "gradedAt": a.graded_at},
            })
        for subject, s in subjects.items():
            s["chapters"] = [{"chapter": ch, "questionCount": n}
                             for ch, n in sorted(chapters[subject].items())]
        return {"subjects": list(subjects.values())}

    # ---- starting -------------------------------------------------------------
    def start_exam(self, user_id: str, exam_id: str) -> dict:
        exam = self.repo.get_exam(exam_id)
        if exam is None or exam.status != "published":
            raise not_found("EXAM_NOT_FOUND", "این امتحان پیدا نشد.")
        first_paid_open = not exam.is_free and not self.repo.has_exam_attempt(user_id, exam.id)
        if first_paid_open:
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

    def start_chapter(self, user_id: str, subject: str, chapter: int) -> dict:
        limit = settings.FINAL_EXAM_CHAPTER_MAX_QUESTIONS
        entitled = self._entitled(user_id)
        exam_ids = None
        if not entitled:
            exam_ids = {e.id for e in self.repo.published_exams()
                        if e.is_free and e.subject == subject}
        questions = self.repo.chapter_questions(subject, chapter, exam_ids, limit)
        if not questions:
            if not entitled and self.repo.chapter_questions(subject, chapter, None, 1):
                self.ent.check(user_id, FINAL_EXAM_OPEN)   # raises the 402
            raise not_found("CHAPTER_EMPTY", "برای این فصل هنوز سؤالی منتشر نشده است.")
        attempt = self.repo.add(FinalExamAttempt(
            user_id=user_id, mode="chapter", subject=subject, chapter=chapter,
            question_ids=[q.id for q in questions]))
        return self.view(attempt)

    # ---- reading an attempt ----------------------------------------------------
    def _attempt(self, user_id: str, attempt_id: str) -> FinalExamAttempt:
        attempt = self.repo.get_attempt(attempt_id, user_id)
        if attempt is None:
            raise not_found("ATTEMPT_NOT_FOUND", "این جلسه پیدا نشد.")
        return attempt

    def get(self, user_id: str, attempt_id: str) -> dict:
        return self.view(self._attempt(user_id, attempt_id))

    def view(self, attempt: FinalExamAttempt) -> dict:
        qs = self.repo.questions_by_ids(attempt.question_ids or [])
        revealed = set(attempt.revealed or [])
        scores = attempt.self_scores or {}
        items = []
        for qid in attempt.question_ids or []:
            q = qs.get(qid)
            if q is None:
                continue
            items.append({
                "id": q.id, "label": q.label, "bodyMd": q.body_md,
                "figures": [figure_url(q.exam_id, f) for f in (q.figures or [])],
                "maxScore": q.max_score, "revealed": qid in revealed,
                "selfScore": scores.get(qid),
                "answer": _answer(q) if qid in revealed else None,
            })
        exam = self.repo.get_exam(attempt.exam_id) if attempt.exam_id else None
        if exam is None and qs:
            exam_for_title = self.repo.get_exam(next(iter(qs.values())).exam_id)
        else:
            exam_for_title = exam
        return {
            "id": attempt.id, "mode": attempt.mode, "examId": attempt.exam_id,
            "titleFa": exam_for_title.title_fa if exam_for_title else "",
            "sessionLabel": exam.session_label if exam else None,
            "subject": attempt.subject or (exam.subject if exam else ""),
            "chapter": attempt.chapter,
            "durationMinutes": exam.duration_minutes if exam else None,
            "startedAt": attempt.started_at, "finishedAt": attempt.finished_at,
            "gradedAt": attempt.graded_at, "totalScore": attempt.total_score,
            "maxTotal": sum(i["maxScore"] for i in items), "questions": items,
        }

    # ---- acting on an attempt ----------------------------------------------------
    def finish(self, user_id: str, attempt_id: str) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        if attempt.mode != "exam":
            raise conflict("NOT_EXAM_MODE", "تمرین فصلی پایان ندارد؛ هر جا خواستی جواب را ببین.")
        if attempt.finished_at is None:
            attempt.finished_at = _now()
            self.repo.save(attempt)
        return self.view(attempt)

    def reveal(self, user_id: str, attempt_id: str, question_id: str) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        if question_id not in (attempt.question_ids or []):
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if attempt.mode == "exam" and attempt.finished_at is None:
            raise conflict("EXAM_NOT_FINISHED", "اول امتحان را تمام کن، بعد جواب‌ها را ببین.")
        q = self.repo.questions_by_ids([question_id]).get(question_id)
        if q is None:
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if question_id not in (attempt.revealed or []):
            attempt.revealed = [*(attempt.revealed or []), question_id]   # new list: JSON change tracking
            self.repo.save(attempt)
        return _answer(q)

    def set_scores(self, user_id: str, attempt_id: str, scores: dict[str, float]) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        ids = set(attempt.question_ids or [])
        revealed = set(attempt.revealed or [])
        qs = self.repo.questions_by_ids([qid for qid in scores if qid in ids])
        for qid, score in scores.items():
            if qid not in ids or qid not in qs:
                raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
            if qid not in revealed:
                raise conflict("ANSWER_NOT_REVEALED", "اول جواب این سؤال را ببین، بعد نمره بده.")
            if not is_valid_score(float(score), qs[qid].max_score):
                raise APIError(422, "INVALID_SCORE",
                               "نمره باید بین ۰ و بارم سؤال و مضربی از ۰٫۲۵ باشد.")
        merged = {**(attempt.self_scores or {}), **{k: float(v) for k, v in scores.items()}}
        attempt.self_scores = merged
        attempt.total_score = round(sum(v for k, v in merged.items() if k in ids), 2)
        if attempt.graded_at is None and ids and ids <= set(merged):
            attempt.graded_at = _now()
        self.repo.save(attempt)
        return self.view(attempt)

    # ---- figures ----------------------------------------------------------------
    def figure_path(self, user_id: str, exam_id: str, name: str) -> str:
        missing = not_found("FIGURE_NOT_FOUND", "تصویر پیدا نشد.")
        if not _EXAM_ID_RE.match(exam_id or "") or not _FIGURE_RE.match(name or ""):
            raise missing
        exam = self.repo.get_exam(exam_id)
        if exam is None:
            raise missing
        allowed = self.repo.user_saw_exam(user_id, exam_id) or (
            exam.status == "published" and (exam.is_free or self._entitled(user_id)))
        if not allowed:
            raise missing     # a locked exam's figures are as hidden as its text
        path = os.path.join(figures_dir(), exam_id, name)
        if not os.path.isfile(path):
            raise missing
        return path
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_service.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/app/repositories/final_exam_repository.py backend/app/services/final_exam_service.py backend/tests/test_final_exam_service.py
git commit -m "feat(final-exam): service for catalog, attempts, reveal and self-scores"
```

---
### Task 3: HTTP API, paywall classification, wiring

**Files:**
- Create: `backend/app/schemas/final_exam.py`
- Create: `backend/app/api/routes/final_exam.py`
- Modify: `backend/app/api/routes/billing_gate.py` (one `ROUTE_GATING` entry, `EXEMPT_ROUTES` entries)
- Modify: `backend/app/main.py:22-24` (import) and the `app.include_router(...)` block
- Test: `backend/tests/test_final_exam_api.py`

**Interfaces:**
- Consumes (Task 2): `FinalExamService` and its dict shapes and error codes.
- Produces these HTTP routes (all need a bearer token; all return 404 `FINAL_EXAM_DISABLED` while the flag is off):

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/api/final-exams/catalog?track=riazi\|tajrobi\|ensani` | — | `CatalogOut` |
| POST | `/api/final-exams/{exam_id}/attempts` | — | `AttemptOut` |
| POST | `/api/final-exams/chapter-attempts` | `{"subject": str, "chapter": int}` | `AttemptOut` |
| GET | `/api/final-exams/attempts/{attempt_id}` | — | `AttemptOut` |
| POST | `/api/final-exams/attempts/{attempt_id}/finish` | — | `AttemptOut` |
| POST | `/api/final-exams/attempts/{attempt_id}/questions/{question_id}/reveal` | — | `AnswerOut` |
| PUT | `/api/final-exams/attempts/{attempt_id}/scores` | `{"scores": {question_id: float}}` | `AttemptOut` |
| GET | `/api/final-exams/figures/{exam_id}/{name}` | — | `image/png` |

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_final_exam_api.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP-level checks for /api/final-exams: flag gating, the full exam flow,
the 402 envelope the upgrade sheet listens for, and figure serving."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import Plan
from backend.app.models.final_exam import FinalExam, FinalExamQuestion

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
client = TestClient(app)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _reset(monkeypatch, tmp_path):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _Session()
    db.add(Plan(id="free", key="free", title_fa="رایگان", is_free=True, limits={}))
    db.commit()
    db.close()
    monkeypatch.setattr(settings, "FINAL_EXAM_ENABLED", True)
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    yield
    app.dependency_overrides.pop(get_db, None)


def _login(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp", json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _exam(is_free=True, figures=()):
    db = _Session()
    exam = FinalExam(subject="chemistry", title_fa="شیمی ۳", tracks=["riazi", "tajrobi"],
                     session_label="خرداد ۱۴۰۳", year=1403, status="published",
                     is_free=is_free)
    exam.questions.append(FinalExamQuestion(
        position=1, label="1", body_md="$\\mathrm{pH}$ را حساب کنید.", max_score=1.0,
        official_answer_md="پاسخ", explanation_md="توضیح", chapter=1,
        figures=list(figures), review_status="approved"))
    db.add(exam)
    db.commit()
    exam_id, qid = exam.id, exam.questions[0].id
    db.close()
    return exam_id, qid


def test_disabled_flag_hides_every_route(monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_ENABLED", False)
    r = client.get("/api/final-exams/catalog", headers=_login())
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "FINAL_EXAM_DISABLED"


def test_requires_auth():
    assert client.get("/api/final-exams/catalog").status_code == 401


def test_full_exam_flow():
    h = _login()
    exam_id, qid = _exam()
    cat = client.get("/api/final-exams/catalog?track=riazi", headers=h).json()
    assert cat["subjects"][0]["exams"][0]["id"] == exam_id

    a = client.post(f"/api/final-exams/{exam_id}/attempts", headers=h).json()
    assert a["mode"] == "exam" and a["questions"][0]["answer"] is None
    early = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/reveal", headers=h)
    assert early.status_code == 409

    client.post(f"/api/final-exams/attempts/{a['id']}/finish", headers=h)
    ans = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/reveal", headers=h)
    assert ans.status_code == 200 and ans.json()["officialAnswerMd"] == "پاسخ"

    bad = client.put(f"/api/final-exams/attempts/{a['id']}/scores",
                     json={"scores": {qid: 0.3}}, headers=h)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_SCORE"
    done = client.put(f"/api/final-exams/attempts/{a['id']}/scores",
                      json={"scores": {qid: 0.75}}, headers=h).json()
    assert done["totalScore"] == 0.75 and done["gradedAt"] is not None


def test_paid_exam_returns_the_402_envelope():
    exam_id, _ = _exam(is_free=False)
    r = client.post(f"/api/final-exams/{exam_id}/attempts", headers=_login())
    assert r.status_code == 402
    assert r.json()["error"]["code"] == "PLAN_REQUIRED"
    assert r.json()["error"]["details"]["feature"] == "final_exam.open"


def test_chapter_attempt_validates_its_body():
    r = client.post("/api/final-exams/chapter-attempts",
                    json={"subject": "chemistry", "chapter": 0}, headers=_login())
    assert r.status_code == 422


def test_figure_is_served_as_png_and_traversal_is_404(tmp_path):
    exam_id, _ = _exam(figures=["q1-1.png"])
    os.makedirs(tmp_path / exam_id)
    (tmp_path / exam_id / "q1-1.png").write_bytes(b"\x89PNG fake")
    h = _login()
    r = client.get(f"/api/final-exams/figures/{exam_id}/q1-1.png", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get(f"/api/final-exams/figures/{exam_id}/..%2Fx.png", headers=h).status_code == 404
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_api.py -v`
Expected: FAIL. The routes return 404 `Not Found` with no `error.code`, and the flow tests KeyError.

- [ ] **Step 3: Write the schemas**

```python
# backend/app/schemas/final_exam.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Wire shapes for /api/final-exams. camelCase, matching
front/curve/src/shared/api/finalExamApi.ts field for field."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class TextbookRef(BaseModel):
    book: str
    grade: int
    chapter: Optional[int] = None
    page: int


class AnswerOut(BaseModel):
    officialAnswerMd: str
    explanationMd: Optional[str] = None
    textbookRefs: list[TextbookRef] = []


class AttemptQuestionOut(BaseModel):
    id: str
    label: str
    bodyMd: str
    figures: list[str]
    maxScore: float
    revealed: bool
    selfScore: Optional[float] = None
    answer: Optional[AnswerOut] = None


class AttemptOut(BaseModel):
    id: str
    mode: Literal["exam", "chapter"]
    examId: Optional[str] = None
    titleFa: str
    sessionLabel: Optional[str] = None
    subject: str
    chapter: Optional[int] = None
    durationMinutes: Optional[int] = None
    startedAt: datetime
    finishedAt: Optional[datetime] = None
    gradedAt: Optional[datetime] = None
    totalScore: float
    maxTotal: float
    questions: list[AttemptQuestionOut]


class LastAttemptOut(BaseModel):
    id: str
    totalScore: float
    gradedAt: Optional[datetime] = None


class CatalogExamOut(BaseModel):
    id: str
    sessionLabel: str
    year: int
    durationMinutes: int
    totalScore: float
    questionCount: int
    isFree: bool
    locked: bool
    tracks: list[str]
    lastAttempt: Optional[LastAttemptOut] = None


class CatalogChapterOut(BaseModel):
    chapter: int
    questionCount: int


class CatalogSubjectOut(BaseModel):
    subject: str
    titleFa: str
    exams: list[CatalogExamOut]
    chapters: list[CatalogChapterOut]


class CatalogOut(BaseModel):
    subjects: list[CatalogSubjectOut]


class ChapterAttemptRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=40)
    chapter: int = Field(ge=1, le=20)


class ScoresRequest(BaseModel):
    scores: dict[str, float] = Field(min_length=1, max_length=60)
```

- [ ] **Step 4: Write the router**

```python
# backend/app/api/routes/final_exam.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI routes for the final exam bank (spec:
docs/superpowers/specs/2026-10-06-final-exam-bank-design.md).

Every rule lives in FinalExamService; these handlers only translate HTTP.
Paywall: starting a PAID exam for the first time is the one charged call
(the service checks before and consumes after) — see billing_gate.py."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import not_found
from backend.app.schemas.final_exam import (
    AnswerOut, AttemptOut, CatalogOut, ChapterAttemptRequest, ScoresRequest)
from backend.app.services.final_exam_service import FinalExamService


def require_final_exam_enabled() -> None:
    """Same kill-switch shape as daily-challenge: off reads as not-built."""
    if not settings.FINAL_EXAM_ENABLED:
        raise not_found("FINAL_EXAM_DISABLED", "This feature is not enabled.")


router = APIRouter(
    prefix="/api/final-exams", tags=["final-exams"],
    dependencies=[Depends(get_current_user), Depends(require_final_exam_enabled)])


@router.get("/catalog", response_model=CatalogOut)
def get_catalog(track: Optional[Literal["riazi", "tajrobi", "ensani"]] = None,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return FinalExamService(db).catalog(user.id, track)


@router.post("/chapter-attempts", response_model=AttemptOut)
def start_chapter_attempt(req: ChapterAttemptRequest, db: Session = Depends(get_db),
                          user=Depends(get_current_user)):
    return FinalExamService(db).start_chapter(user.id, req.subject, req.chapter)


@router.post("/{exam_id}/attempts", response_model=AttemptOut)
def start_exam_attempt(exam_id: str, db: Session = Depends(get_db),
                       user=Depends(get_current_user)):
    return FinalExamService(db).start_exam(user.id, exam_id)


@router.get("/attempts/{attempt_id}", response_model=AttemptOut)
def get_attempt(attempt_id: str, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    return FinalExamService(db).get(user.id, attempt_id)


@router.post("/attempts/{attempt_id}/finish", response_model=AttemptOut)
def finish_attempt(attempt_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return FinalExamService(db).finish(user.id, attempt_id)


@router.post("/attempts/{attempt_id}/questions/{question_id}/reveal", response_model=AnswerOut)
def reveal_answer(attempt_id: str, question_id: str, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    return FinalExamService(db).reveal(user.id, attempt_id, question_id)


@router.put("/attempts/{attempt_id}/scores", response_model=AttemptOut)
def set_scores(attempt_id: str, req: ScoresRequest, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return FinalExamService(db).set_scores(user.id, attempt_id, req.scores)


@router.get("/figures/{exam_id}/{name}")
def get_figure(exam_id: str, name: str, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return FileResponse(FinalExamService(db).figure_path(user.id, exam_id, name),
                        media_type="image/png")
```

- [ ] **Step 5: Classify the routes and wire the router**

In `backend/app/api/routes/billing_gate.py`:

1. Add this block to `ROUTE_GATING`, after the daily-challenge block:

```python
    # -- final exam bank -----------------------------------------------------
    # handler-resolved: a FREE exam is not gated at all, and a paid one is
    # charged only on the learner's first open of that exam — whether to check
    # and whether to charge both depend on the exam row, not the path.
    ("POST", "/api/final-exams/{exam_id}/attempts"): HANDLER_RESOLVED,
```

2. Add this block to `EXEMPT_ROUTES`, after the daily-challenge block:

```python
    # -- final exam bank: reads, grading and snapshots of already-opened
    #    attempts. chapter-attempts filters by entitlement and never charges
    #    (a non-entitled learner just gets the free questions); figures are
    #    access-checked by the service but serving a stored file costs nothing.
    ("GET", "/api/final-exams/catalog"),
    ("POST", "/api/final-exams/chapter-attempts"),
    ("GET", "/api/final-exams/attempts/{attempt_id}"),
    ("POST", "/api/final-exams/attempts/{attempt_id}/finish"),
    ("POST", "/api/final-exams/attempts/{attempt_id}/questions/{question_id}/reveal"),
    ("PUT", "/api/final-exams/attempts/{attempt_id}/scores"),
    ("GET", "/api/final-exams/figures/{exam_id}/{name}"),
```

In `backend/app/main.py`, extend the routes import to `billing, devices, app_release, final_exam)`. Add `app.include_router(final_exam.router)` after `app.include_router(app_release.internal_router)`.

- [ ] **Step 6: Run tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_api.py backend/tests/test_billing_route_coverage.py -v`
Expected: every `test_final_exam_api.py` test passes. In `test_billing_route_coverage.py`, everything passes except the known baseline `test_no_admin_routes_exist_unclassified`, which must still fail for the same reason and no new one.

- [ ] **Step 7: Commit**

```bash
git add backend/app/schemas/final_exam.py backend/app/api/routes/final_exam.py backend/app/api/routes/billing_gate.py backend/app/main.py backend/tests/test_final_exam_api.py
git commit -m "feat(final-exam): /api/final-exams routes behind FINAL_EXAM_ENABLED"
```

---

### Task 4: Publishing rules and the admin panel (CURRICULUM tier)

**Files:**
- Create: `backend/app/services/final_exam_publish.py`
- Create: `backend/app/admin/final_exam_preview.py`
- Modify: `backend/app/admin/roles.py` (the `Tier` enum, `_MATRIX`, module docstring)
- Modify: `backend/app/admin/views.py` (`COLUMN_LABELS`, two new view classes, `build_views()`)
- Test: `backend/tests/test_final_exam_admin.py`

**Interfaces:**
- Consumes (Tasks 1–2): the models, plus `figures_dir()` and `is_valid_score()` from `final_exam_service`.
- Produces:
  - `PublishError(ValueError)`
  - `publish_exam(db, exam) -> None`
  - `archive_exam(db, exam) -> None`
  - `ensure_deletable(exams) -> None`
  - `exam_key(exam) -> tuple`
  - `render_exam_preview(exam, questions) -> str`
  - `Tier.CURRICULUM`
  - `FinalExamView` and `FinalExamQuestionView`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_final_exam_admin.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What staff can and cannot do to an exam: publish only a fully reviewed one,
never delete one learners took, and only from the CURRICULUM tier."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.admin.final_exam_preview import render_exam_preview
from backend.app.admin.roles import Role, Tier, can_read, can_write
from backend.app.admin.views import FinalExamQuestionView, FinalExamView, build_views
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.final_exam import FinalExam, FinalExamQuestion
from backend.app.services.final_exam_publish import (
    PublishError, archive_exam, ensure_deletable, publish_exam)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _exam(db, *, scores=(10.0, 10.0), status="draft", review="approved", answer="پاسخ"):
    exam = FinalExam(subject="chemistry", title_fa="شیمی ۳", tracks=["riazi", "tajrobi"],
                     session_label="خرداد ۱۴۰۳", year=1403, status=status)
    for i, s in enumerate(scores):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md="سؤال", max_score=s,
            official_answer_md=answer, review_status=review))
    db.add(exam)
    db.commit()
    return exam


def test_publish_happy_path(db):
    exam = _exam(db)
    publish_exam(db, exam)
    assert exam.status == "published"


@pytest.mark.parametrize("kwargs,needle", [
    ({"review": "draft"}, "تأیید نشده"),
    ({"scores": (10.0, 9.75)}, "جمع بارم"),
    ({"answer": "  "}, "پاسخ رسمی"),
    ({"scores": ()}, "هیچ سؤالی"),
    ({"status": "published"}, "پیش‌نویس"),
])
def test_publish_refuses_an_incomplete_exam(db, kwargs, needle):
    exam = _exam(db, **kwargs)
    with pytest.raises(PublishError) as e:
        publish_exam(db, exam)
    assert needle in str(e.value)


def test_a_second_published_copy_of_the_same_paper_is_refused(db):
    publish_exam(db, _exam(db))
    with pytest.raises(PublishError) as e:
        publish_exam(db, _exam(db))
    assert "بایگانی" in str(e.value)


def test_archive_only_from_published(db):
    exam = _exam(db)
    with pytest.raises(PublishError):
        archive_exam(db, exam)
    publish_exam(db, exam)
    archive_exam(db, exam)
    assert exam.status == "archived"


def test_only_drafts_are_deletable(db):
    ensure_deletable([_exam(db)])
    with pytest.raises(PublishError):
        ensure_deletable([_exam(db, status="published")])


def test_curriculum_tier_is_owner_and_content_only():
    assert can_write(Role.OWNER, Tier.CURRICULUM) is True
    assert can_write(Role.CONTENT, Tier.CURRICULUM) is True
    assert can_read(Role.CONTENT, Tier.CURRICULUM) is True
    assert can_read(Role.SUPPORT, Tier.CURRICULUM) is False
    assert can_read(Role.QUALITY, Tier.CURRICULUM) is False


def test_views_are_registered_on_the_curriculum_tier():
    def flat(items):
        for v in items:
            yield from (flat(v.views) if hasattr(v, "views") else [v])
    views = list(flat(build_views()))
    exam_views = [v for v in views if isinstance(v, (FinalExamView, FinalExamQuestionView))]
    assert len(exam_views) == 2
    assert all(v.tier == Tier.CURRICULUM for v in exam_views)


def test_preview_embeds_content_safely(db):
    exam = _exam(db)
    exam.questions[0].body_md = "خطر </script><script>alert(1)</script> $x^2$"
    html = render_exam_preview(exam, exam.questions)
    assert "</script><script>alert(1)" not in html
    assert "x^2" in html
    assert "شیمی ۳" in html
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_admin.py -v`
Expected: FAIL with `ImportError` (no `final_exam_preview`, `Tier.CURRICULUM`, or `FinalExamView`).

- [ ] **Step 3: Write the publishing rules**

```python
# backend/app/services/final_exam_publish.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What it takes for an exam to reach learners, and what can never be undone.

Publishing is the one gate between AI-extracted text and a student, so it
refuses anything not fully reviewed. Deleting is allowed only for drafts: a
published or archived exam has attempts pointing at it, and those are a
learner's record. Archiving is the reversible form of "take it down".
"""
from sqlalchemy.orm import Session

from backend.app.models.final_exam import FinalExam


class PublishError(ValueError):
    """A Persian, staff-facing reason the action was refused."""


def exam_key(exam: FinalExam) -> tuple:
    return (exam.subject, exam.grade, exam.session_label, tuple(sorted(exam.tracks or [])))


def publish_exam(db: Session, exam: FinalExam) -> None:
    if exam.status != "draft":
        raise PublishError("فقط امتحانِ پیش‌نویس منتشر می‌شود.")
    questions = list(exam.questions)
    if not questions:
        raise PublishError("این امتحان هیچ سؤالی ندارد.")
    pending = [q.label for q in questions if q.review_status != "approved"]
    if pending:
        raise PublishError("این سؤال‌ها هنوز تأیید نشده‌اند: " + "، ".join(pending))
    unanswered = [q.label for q in questions if not (q.official_answer_md or "").strip()]
    if unanswered:
        raise PublishError("این سؤال‌ها پاسخ رسمی ندارند: " + "، ".join(unanswered))
    total = sum(q.max_score for q in questions)
    if abs(total - exam.total_score) > 1e-6:
        raise PublishError(f"جمع بارم سؤال‌ها ({total:g}) با نمرهٔ کل امتحان "
                           f"({exam.total_score:g}) برابر نیست.")
    clash = db.query(FinalExam).filter(
        FinalExam.id != exam.id, FinalExam.status == "published",
        FinalExam.subject == exam.subject, FinalExam.session_label == exam.session_label).all()
    if any(exam_key(other) == exam_key(exam) for other in clash):
        raise PublishError("نسخهٔ منتشرشدهٔ دیگری از همین امتحان هست؛ اول آن را بایگانی کن.")
    exam.status = "published"
    db.commit()


def archive_exam(db: Session, exam: FinalExam) -> None:
    if exam.status != "published":
        raise PublishError("فقط امتحانِ منتشرشده بایگانی می‌شود.")
    exam.status = "archived"
    db.commit()


def ensure_deletable(exams) -> None:
    if any(e.status != "draft" for e in exams):
        raise PublishError("امتحانِ منتشرشده یا بایگانی‌شده حذف نمی‌شود؛ "
                           "کارنامهٔ دانش‌آموزها به آن وصل است. بایگانی‌اش کن.")
```

- [ ] **Step 4: Write the preview page**

The data is embedded as JSON with `</` escaped, so no question text can close the script tag. Markdown is rendered by marked, sanitized by DOMPurify, then KaTeX auto-render runs. All three load from cdnjs. Figures are inlined as data URIs, because the learner figure route needs a learner token.

```python
# backend/app/admin/final_exam_preview.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only staff preview of an exam exactly as learners will see the text:
Markdown + KaTeX, figures inline. Without it a broken $...$ is invisible
until a student hits it."""
import base64
import html
import json
import os

from backend.app.services.final_exam_service import figures_dir

_CDN = "https://cdnjs.cloudflare.com/ajax/libs"
_TEMPLATE = """<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="__CDN__/KaTeX/0.16.11/katex.min.css">
<script src="__CDN__/KaTeX/0.16.11/katex.min.js"></script>
<script src="__CDN__/KaTeX/0.16.11/contrib/auto-render.min.js"></script>
<script src="__CDN__/marked/12.0.2/marked.min.js"></script>
<script src="__CDN__/dompurify/3.1.6/purify.min.js"></script>
<style>
body{font-family:Vazirmatn,Tahoma,sans-serif;max-width:860px;margin:24px auto;padding:0 16px;line-height:1.9;background:#fff;color:#111}
.q{border:1px solid #ddd;border-radius:10px;padding:12px 16px;margin:16px 0}
.meta{color:#666;font-size:13px}.draft{color:#b45309}.ok{color:#047857}
h3{margin:4px 0}.box{background:#f6f6f6;border-radius:8px;padding:8px 12px;margin-top:8px}
img{max-width:100%;border:1px solid #eee}
</style></head><body>
<h1>__TITLE__</h1><div id="root"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const qs = JSON.parse(document.getElementById('data').textContent);
const md = (s) => DOMPurify.sanitize(marked.parse(s || ''));
const root = document.getElementById('root');
for (const q of qs) {
  const el = document.createElement('div'); el.className = 'q';
  el.innerHTML = `<h3>سؤال ${q.label} <span class="meta">بارم ${q.maxScore} · فصل ${q.chapter ?? '—'}</span>
    <span class="${q.status === 'approved' ? 'ok' : 'draft'}">${q.status}</span></h3>
    <div>${md(q.body)}</div>${q.figures.map((f) => `<img src="${f}">`).join('')}
    <div class="box"><b>پاسخ رسمی</b>${md(q.answer)}</div>
    <div class="box"><b>توضیح</b>${md(q.explanation || '—')}</div>
    <div class="meta">${q.refs.map((r) => `${r.book} ص ${r.page}`).join('، ')}</div>`;
  root.appendChild(el);
}
renderMathInElement(document.body, {delimiters: [{left: '$$', right: '$$', display: true}, {left: '$', right: '$', display: false}]});
</script></body></html>"""


def figure_data_uri(exam_id: str, name: str) -> str:
    path = os.path.join(figures_dir(), exam_id, os.path.basename(name))
    try:
        with open(path, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
    except OSError:
        return ""


def render_exam_preview(exam, questions) -> str:
    data = [{
        "label": q.label, "maxScore": q.max_score, "chapter": q.chapter,
        "status": q.review_status, "body": q.body_md,
        "answer": q.official_answer_md, "explanation": q.explanation_md or "",
        "figures": [u for u in (figure_data_uri(exam.id, f) for f in (q.figures or [])) if u],
        "refs": list(q.textbook_refs or []),
    } for q in sorted(questions, key=lambda q: q.position)]
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(f"{exam.title_fa} — {exam.session_label}")
    return (_TEMPLATE.replace("__CDN__", _CDN).replace("__TITLE__", title)
            .replace("__DATA__", payload))
```

- [ ] **Step 5: Add the CURRICULUM tier**

In `backend/app/admin/roles.py`:

1. Add to the module docstring's tier list, after `PRIVATE_DOCS`:

```
  CURRICULUM     official teaching material staff author and review — the final
                 exam bank. No learner data at all; written by OWNER and CONTENT,
                 the one role whose job it is.
```

2. Add `CURRICULUM = "curriculum"` to `class Tier`.

3. Change the OWNER and CONTENT rows of `_MATRIX`:

```python
    Role.OWNER: (
        frozenset(Tier),
        frozenset({Tier.OPERATIONAL, Tier.IDENTITY, Tier.BILLING, Tier.CURRICULUM}),
    ),
    ...
    Role.CONTENT: (
        frozenset({Tier.OPERATIONAL, Tier.CURRICULUM}),
        frozenset({Tier.CURRICULUM}),
    ),
```

SUPPORT and QUALITY stay unchanged.

- [ ] **Step 6: Add the two admin views**

In `backend/app/admin/views.py`:

**Imports.** Add these:
- `import shutil`, `import os`, `import json`
- `from starlette.responses import HTMLResponse`
- `from starlette_admin.actions import action, row_action`
- `from starlette_admin.exceptions import ActionFailed`
- `from backend.app.models import final_exam`
- `from backend.app.admin.final_exam_preview import render_exam_preview`
- `from backend.app.services.final_exam_publish import PublishError, archive_exam, ensure_deletable, publish_exam`
- `from backend.app.services.final_exam_service import figures_dir, is_valid_score`

**`COLUMN_LABELS`.** Add these entries. Where a key already exists, keep the existing label and skip the duplicate.

```python
    "title_fa": "عنوان", "tracks": "رشته‌ها", "session_label": "نوبت امتحان", "year": "سال",
    "duration_minutes": "مدت (دقیقه)", "total_score": "نمرهٔ کل", "ingest_warnings": "هشدارهای استخراج",
    "source_questions_pdf": "PDF سؤال", "source_key_pdf": "PDF راهنما", "exam_id": "امتحان",
    "position": "ترتیب", "label": "شماره", "body_md": "متن سؤال", "max_score": "بارم",
    "official_answer_md": "پاسخ رسمی", "explanation_md": "توضیح", "textbook_refs": "ارجاع کتاب",
    "chapter": "فصل", "review_status": "وضعیت بازبینی", "figures": "شکل‌ها",
```

**View classes.** Add these after `PlanView`:

```python
class FinalExamView(BaseView):
    """Exams arrive as drafts from backend/scripts/ingest_final_exam.py; staff
    review them here and publish. Never created by hand (the extraction is the
    point), never deleted once learners could have taken them — see
    services/final_exam_publish.py for every rule this view enforces."""
    fields = ["id", "title_fa", "subject", "grade", "tracks", "session_label", "year",
              "duration_minutes", "total_score", "status", "is_free", "ingest_warnings",
              "source_questions_pdf", "source_key_pdf", "created_at"]
    exclude_fields_from_list = ["ingest_warnings", "source_questions_pdf", "source_key_pdf"]
    exclude_fields_from_edit = ["id", "status", "ingest_warnings", "source_questions_pdf",
                                "source_key_pdf", "created_at"]
    sortable_fields = ["year", "subject", "status", "created_at"]
    actions = ["publish", "archive", "delete"]
    row_actions = ["view", "edit", "preview", "delete"]

    def can_create(self, request: Request) -> bool:
        return False

    def _guard(self, request: Request) -> None:
        if not can_write(self._role(request), self.tier):
            raise ActionFailed("اجازهٔ این کار را ندارید.")

    async def delete(self, request: Request, pks):
        session = request.state.session
        exams = [e for e in (session.get(final_exam.FinalExam, pk) for pk in pks) if e]
        try:
            ensure_deletable(exams)
        except PublishError as exc:
            raise ActionFailed(str(exc)) from exc
        count = await super().delete(request, pks)
        for e in exams:
            shutil.rmtree(os.path.join(figures_dir(), e.id), ignore_errors=True)
        return count

    async def _apply(self, request: Request, pks, fn, verb: str) -> str:
        self._guard(request)
        session = request.state.session
        for pk in pks:
            exam = session.get(final_exam.FinalExam, pk)
            if exam is None:
                continue
            try:
                fn(session, exam)
            except PublishError as exc:
                raise ActionFailed(f"{exam.title_fa} {exam.session_label}: {exc}") from exc
            audit.record(request, verb, view_identity=self.key, tier=self.tier, row_pk=pk)
        return f"{len(pks)} امتحان انجام شد."

    @action(name="publish", text="انتشار", confirmation="امتحان‌های انتخاب‌شده منتشر شوند؟",
            submit_btn_text="انتشار")
    async def publish_action(self, request: Request, pks) -> str:
        return await self._apply(request, pks, publish_exam, "publish")

    @action(name="archive", text="بایگانی", confirmation="امتحان‌های انتخاب‌شده از دسترس خارج شوند؟",
            submit_btn_text="بایگانی")
    async def archive_action(self, request: Request, pks) -> str:
        return await self._apply(request, pks, archive_exam, "archive")

    @row_action(name="preview", text="پیش‌نمایش", icon_class="fa fa-eye", custom_response=True)
    async def preview_row_action(self, request: Request, pk):
        exam = request.state.session.get(final_exam.FinalExam, pk)
        if exam is None:
            raise ActionFailed("امتحان پیدا نشد.")
        return HTMLResponse(render_exam_preview(exam, list(exam.questions)))


class FinalExamQuestionView(BaseView):
    """Per-question review: fix the extracted text, answer and explanation, then
    approve. Creating or deleting single questions is not offered — a question
    list comes from one paper, so a fix to its shape is a re-ingest."""
    fields = ["id", "exam_id", "position", "label",
              EnumField("review_status", choices=(("draft", "پیش‌نویس"), ("approved", "تأییدشده"))),
              "max_score", "chapter", TextAreaField("body_md"),
              TextAreaField("official_answer_md"), TextAreaField("explanation_md"),
              "textbook_refs", "figures"]
    exclude_fields_from_list = ["body_md", "official_answer_md", "explanation_md",
                                "textbook_refs", "figures"]
    exclude_fields_from_edit = ["id", "exam_id", "figures"]
    searchable_fields = ["exam_id", "label"]
    sortable_fields = ["exam_id", "position"]
    actions = ["approve"]

    def can_create(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    async def validate(self, request: Request, data: dict) -> None:
        errors = {}
        score = data.get("max_score")
        if score is not None and not is_valid_score(float(score), float(score)):
            errors["max_score"] = "بارم باید عددی نامنفی و مضربی از ۰٫۲۵ باشد."
        refs = data.get("textbook_refs")
        if isinstance(refs, str):
            try:
                refs = json.loads(refs or "[]")
            except ValueError:
                refs = None
        if refs is not None and not (isinstance(refs, list) and all(
                isinstance(r, dict) and isinstance(r.get("page"), int) for r in refs)):
            errors["textbook_refs"] = 'باید فهرستی از {"book", "grade", "chapter", "page"} باشد.'
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)

    @action(name="approve", text="تأیید سؤال‌ها", confirmation="سؤال‌های انتخاب‌شده تأیید شوند؟",
            submit_btn_text="تأیید")
    async def approve_action(self, request: Request, pks) -> str:
        if not can_write(self._role(request), self.tier):
            raise ActionFailed("اجازهٔ این کار را ندارید.")
        session = request.state.session
        for pk in pks:
            q = session.get(final_exam.FinalExamQuestion, pk)
            if q is not None:
                q.review_status = "approved"
        session.commit()
        audit.record(request, "approve", view_identity=self.key, tier=self.tier,
                     row_pk=",".join(str(p) for p in pks)[:64])
        return f"{len(pks)} سؤال تأیید شد."
```

**`build_views()`.** Add this group to the returned list, after the «مسیر یادگیری» DropDown:

```python
        DropDown("امتحان نهایی", icon="fa fa-file-alt", views=[
            # Official curriculum material — no learner data; written by OWNER and CONTENT.
            FinalExamView(final_exam.FinalExam, menu_label="امتحان‌ها",
                          display_name="امتحان", tier=Tier.CURRICULUM),
            FinalExamQuestionView(final_exam.FinalExamQuestion, menu_label="سؤال‌ها",
                                  display_name="سؤال", tier=Tier.CURRICULUM),
        ]),
```

If `Request`, `can_write`, `EnumField`, `TextAreaField` or `FormValidationError` are not already imported in `views.py`, import them. `EnumField`, `TextAreaField` and `FormValidationError` already are, as of `views.py:30-31`.

- [ ] **Step 7: Run tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_admin.py backend/tests/test_admin_panel.py backend/tests/test_billing_admin.py -v`
Expected: all PASS.

- [ ] **Step 8: Commit**

```bash
git add backend/app/services/final_exam_publish.py backend/app/admin/final_exam_preview.py backend/app/admin/roles.py backend/app/admin/views.py backend/tests/test_final_exam_admin.py
git commit -m "feat(final-exam): publish rules and admin review under a CURRICULUM tier"
```

---
### Task 5: Ingest — page rendering, vision reading, question/answer matching

**Files:**
- Modify: `ai/rag/vision.py`. Add `read_page_json()`; this module stays the only place that sends an image to the gateway.
- Modify: `ai/config/prompts.yaml`. Add a `final_exam:` section at the end with `page` and `explanation_system`. `explanation_system` is used in Task 6 but written here so the prompts sit together.
- Create: `ai/ingest/final_exam_pages.py`
- Create: `ai/ingest/final_exam_extract.py`
- Test: `backend/tests/test_final_exam_extract.py`

**Interfaces:**
- Produces:
  - `vision.read_page_json(image_png: bytes, prompt: str, *, max_tokens=6000) -> dict`. Raises `VisionError` after one retry.
  - `RenderedPage(index, source, image)` with `.png() -> bytes`. `source` is one of `"questions" | "key" | "combined"`.
  - `render_pdf(path, source, resolution=150) -> list[RenderedPage]`
  - `crop_figure(page, bbox, out_path) -> None`. `bbox` is fractions 0..1 `[x0, y0, x1, y1]`. Raises `ValueError` on an empty box.
  - Dataclasses `Figure(page_index, source, bbox)` and `MatchedQuestion(position, label, body_md, max_score, figures, answer_md, book_pages)`.
  - `Extraction(questions: list[MatchedQuestion], warnings: list[str])`
  - `normalize_label(raw) -> str` and `to_number(raw) -> float | None`
  - `extract_exam(pages, read_page: Callable[[RenderedPage], dict], total_score=20.0) -> Extraction`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_final_exam_extract.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turning vision readings of exam pages into matched question/answer pairs.
No network: the vision call is injected."""
import pytest
from PIL import Image

import ai.rag.vision as vision
from ai.ingest.final_exam_extract import extract_exam, normalize_label, to_number
from ai.ingest.final_exam_pages import RenderedPage, crop_figure


def _page(index, source="questions"):
    return RenderedPage(index, source, Image.new("RGB", (100, 200), "white"))


def _q(label, body="متن", score=1.0, figures=()):
    return {"label": label, "body_md": body, "max_score": score,
            "figures": [{"bbox": b} for b in figures]}


def _a(label, text="جواب", pages=()):
    return {"label": label, "answer_md": text, "pages": list(pages)}


# ---- Review Focus 1: Persian digits ----------------------------------------
@pytest.mark.parametrize("raw,label", [("۳", "3"), ("3", "3"), (" ۱۲ ", "12"), ("٤-", "4"), ("3)", "3")])
def test_normalize_label(raw, label):
    assert normalize_label(raw) == label


@pytest.mark.parametrize("raw,num", [("۱/۷۵", 1.75), ("1.25", 1.25), (0.75, 0.75), ("۰٫۵", 0.5),
                                     ("", None), (None, None), ("abc", None)])
def test_to_number(raw, num):
    assert to_number(raw) == num


def test_persian_and_latin_labels_still_match():
    readings = {
        0: {"page_kind": "questions", "questions": [_q("۱", score="۱۰"), _q("۲", score="۱۰")], "answers": []},
        1: {"page_kind": "key", "questions": [], "answers": [_a("1", pages=["۴۰"]), _a("2")]},
    }
    pages = [_page(0, "questions"), _page(0, "key")]
    result = extract_exam(pages, lambda p: readings[0 if p.source == "questions" else 1])
    assert [(q.label, q.max_score, q.answer_md, q.book_pages) for q in result.questions] == [
        ("1", 10.0, "جواب", [40]), ("2", 10.0, "جواب", [])]
    assert result.warnings == []


def test_a_question_continued_on_the_next_page_is_merged():
    readings = [
        {"page_kind": "questions", "questions": [_q("1", "الف", 20.0)], "answers": []},
        {"page_kind": "questions", "questions": [_q("1", "ب", None, figures=[[0, 0, 0.5, 0.5]])], "answers": []},
        {"page_kind": "key", "questions": [], "answers": [_a("1")]},
    ]
    pages = [_page(0), _page(1), _page(0, "key")]
    result = extract_exam(pages, lambda p: readings[p.index if p.source == "questions" else 2])
    (q,) = result.questions
    assert q.body_md == "الف\n\nب" and q.max_score == 20.0
    assert [(f.page_index, f.source) for f in q.figures] == [(1, "questions")]


def test_mismatches_become_warnings_not_failures():
    readings = [
        {"page_kind": "questions", "questions": [_q("1", score=1.5), _q("2", score=None)], "answers": []},
        {"page_kind": "key", "questions": [], "answers": [_a("1"), _a("9")]},
    ]
    result = extract_exam([_page(0), _page(0, "key")],
                          lambda p: readings[0 if p.source == "questions" else 1])
    text = "\n".join(result.warnings)
    assert "سؤال 2: پاسخی" in text
    assert "سؤال 2: بارم" in text
    assert "پاسخ 9" in text
    assert "جمع بارم" in text
    assert len(result.questions) == 2


def test_an_unreadable_page_is_skipped_with_a_warning():
    def read(p):
        if p.index == 1:
            raise vision.VisionError("cut off")
        return {"page_kind": "questions", "questions": [_q("1", score=20)], "answers": []}
    result = extract_exam([_page(0), _page(1)], read)
    assert len(result.questions) == 1
    assert any("صفحهٔ 2" in w and "cut off" in w for w in result.warnings)


def test_combined_pdf_pages_are_sorted_by_what_vision_says_they_are():
    readings = [
        {"page_kind": "questions", "questions": [_q("1", score=20)], "answers": []},
        {"page_kind": "key", "questions": [], "answers": [_a("1")]},
    ]
    result = extract_exam([_page(0, "combined"), _page(1, "combined")], lambda p: readings[p.index])
    assert result.questions[0].answer_md == "جواب" and result.warnings == []


def test_a_key_page_inside_the_questions_file_is_flagged():
    result = extract_exam([_page(0, "questions")],
                          lambda p: {"page_kind": "key", "questions": [], "answers": []})
    assert any("جور نیست" in w for w in result.warnings)


def test_crop_figure_writes_a_png_and_refuses_an_empty_box(tmp_path):
    out = tmp_path / "e" / "q1-1.png"
    crop_figure(_page(0), [0.1, 0.1, 0.5, 0.5], str(out))
    assert out.read_bytes()[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        crop_figure(_page(0), [0.5, 0.5, 0.5, 0.9], str(tmp_path / "x.png"))


def test_read_page_json_retries_once_then_refuses(monkeypatch):
    calls = []
    def fake(payload):
        calls.append(payload)
        return {"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}
    monkeypatch.setattr(vision, "_post_chat", fake)
    with pytest.raises(vision.VisionError):
        vision.read_page_json(b"png", "prompt")
    assert len(calls) == 2


def test_read_page_json_returns_the_object(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: {"choices": [{
        "finish_reason": "stop", "message": {"content": '```json\n{"page_kind": "other"}\n```'}}]})
    assert vision.read_page_json(b"png", "prompt") == {"page_kind": "other"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_extract.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ai.ingest.final_exam_extract'`

- [ ] **Step 3: Add `read_page_json` to `ai/rag/vision.py`**

Add `import base64` to the imports. Then add at the end of the file:

```python
def read_page_json(image_png: bytes, prompt: str, *, max_tokens: int = 6000) -> Dict[str, Any]:
    """One page image in, one JSON object out — for OFFLINE ingest (the final
    exam bank), not the tutor flow. Same paranoia as `read_image`: a cut-off
    reply or non-JSON is refused, with exactly one retry. Shape validation is
    the caller's job (ai/ingest/final_exam_extract.py)."""
    b64 = base64.b64encode(image_png).decode("ascii")
    messages = [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
    ]}]
    payload = _payload(messages)
    payload["max_tokens"] = max_tokens

    def attempt() -> Dict[str, Any]:
        return _parse(_extract(_post_chat(payload)))

    try:
        return attempt()
    except VisionError as first:
        log.warning("read_page_json: first attempt rejected (%s); retrying once", first)
        return attempt()
```

- [ ] **Step 4: Add the prompts**

Append to `ai/config/prompts.yaml`. These are read with `get_prompt` and never `.format`-ed, so braces need no escaping.

```yaml
final_exam:
  # One page of an official final exam OR its correction guide -> JSON.
  # Read raw via get_prompt (never .format), so braces below are literal.
  page: |
    You are digitizing ONE page of an official Iranian grade-12 final exam (امتحان نهایی)
    or of its official correction guide (راهنمای تصحیح). Return ONLY one JSON object —
    no prose, no code fence:
    {"page_kind": "questions" | "key" | "other",
     "questions": [{"label": "1", "body_md": "...", "max_score": 1.75,
                    "figures": [{"bbox": [x0, y0, x1, y1]}]}],
     "answers": [{"label": "1", "answer_md": "...", "pages": [4, 40]}]}
    Rules:
    - page_kind: "questions" for a page of exam questions (table with ردیف and نمره columns);
      "key" for a page of the correction guide (its header says راهنمای تصحیح);
      "other" for anything else (cover, blank, instructions only).
    - One entry per numbered row (ردیف). label = the row number as printed.
      Sub-parts (الف، ب، ج …) stay inside that row, each on its own line.
    - body_md / answer_md: the Persian text VERBATIM, in Markdown. Every formula, chemical
      formula, equation, unit with exponent, sub- or superscript goes in LaTeX between $...$
      (e.g. $\mathrm{H_2O}$, $\mathrm{pH}=3$, $x^2$). Keep blanks as «……» and keep choices
      in parentheses as printed. Do not solve, shorten, translate or add anything.
    - max_score: the number in the نمره column of that row as a decimal (۱/۷۵ -> 1.75);
      null if you cannot read it.
    - figures: only for drawings, diagrams, charts or tables that cannot be written as text.
      bbox = fractions of the page width/height (0..1), origin top-left. Omit when none.
    - answers: one per row of the guide. Copy the guide's text including per-part scores
      like (۰/۲۵). pages = the textbook page numbers the guide cites («ص ۴۰» -> 40); [] if none.
    - A row that continues from the previous page repeats that row's label.
    - questions is [] on a key page; answers is [] on a questions page.
  explanation_system: |
    تو معلم دلسوز دبیرستان هستی و برای دانش‌آموز پایهٔ دوازدهم که امتحان نهایی را تمرین می‌کند،
    حل قدم‌به‌قدم یک سؤال را می‌نویسی.
    قواعد:
    - فقط از «پاسخ رسمی» و «متن کتاب درسی» که داده شده استفاده کن. اگر قدمی در این دو نیست، ننویسش.
    - جواب نهایی تو باید دقیقاً با پاسخ رسمی یکی باشد.
    - برای هر بخش (الف، ب، …) جدا و با قدم‌های شماره‌دار، کوتاه و ساده بنویس.
    - همهٔ فرمول‌ها و نمادها را بین $...$ بنویس.
    - در پایان، فقط اگر از پاسخ رسمی برمی‌آید، یک خط «نکتهٔ امتحانی» بنویس: جایی که نمره کم می‌شود.
    خروجی فقط متن Markdown است.
```

- [ ] **Step 5: Write page rendering**

```python
# ai/ingest/final_exam_pages.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Official final exam PDFs -> page images, and figure crops from them.

Every page goes through vision: the question PDFs carry a text layer but its
Persian is reversed and shuffled, and the correction guides are pure scans
(see the spec's «منبع داده» section)."""
import io
import os
from dataclasses import dataclass

import pdfplumber
from PIL import Image


@dataclass
class RenderedPage:
    index: int            # 0-based page number inside its source PDF
    source: str           # "questions" | "key" | "combined"
    image: Image.Image

    def png(self) -> bytes:
        buf = io.BytesIO()
        self.image.save(buf, format="PNG")
        return buf.getvalue()


def render_pdf(path: str, source: str, resolution: int = 150) -> list[RenderedPage]:
    with pdfplumber.open(path) as pdf:
        return [RenderedPage(i, source, page.to_image(resolution=resolution).original.convert("RGB"))
                for i, page in enumerate(pdf.pages)]


def crop_figure(page: RenderedPage, bbox, out_path: str) -> None:
    """`bbox` is [x0, y0, x1, y1] as fractions of the page, top-left origin —
    the shape the vision prompt asks for. A small margin keeps edge strokes."""
    x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in bbox)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"empty figure box {list(bbox)}")
    w, h = page.image.size
    pad = 0.01
    box = (int(max(x0 - pad, 0) * w), int(max(y0 - pad, 0) * h),
           int(min(x1 + pad, 1) * w), int(min(y1 + pad, 1) * h))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    page.image.crop(box).save(out_path, format="PNG")
```

- [ ] **Step 6: Write extraction and matching**

```python
# ai/ingest/final_exam_extract.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vision readings of exam pages -> matched (question, official answer) pairs.

Nothing here fails an exam for one bad page or one missing answer: the output
is a DRAFT that a person reviews, so every gap becomes a Persian warning on the
exam instead of an exception. The vision call is injected (`read_page`) so the
whole module is testable offline."""
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from ai.ingest.final_exam_pages import RenderedPage

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_SOURCE_FA = {"questions": "فایل سؤال", "key": "فایل راهنما", "combined": "فایل"}
PAGE_KINDS = ("questions", "key", "other")


def normalize_label(raw) -> str:
    """«۳», "3", " 3) " all name row 3 — the guide and the paper rarely agree on digits."""
    return re.sub(r"[\s\-–—.():]+", "", str(raw or "").translate(_DIGITS))


def to_number(raw) -> Optional[float]:
    """Scores are printed as ۱/۷۵ — a slash is the Persian decimal point."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).translate(_DIGITS).replace("/", ".").replace("٫", ".").strip()
    try:
        return float(text)
    except ValueError:
        return None


@dataclass
class Figure:
    page_index: int
    source: str
    bbox: list


@dataclass
class _Question:
    label: str
    body_md: str
    max_score: Optional[float]
    figures: list = field(default_factory=list)


@dataclass
class _Answer:
    label: str
    answer_md: str
    pages: list = field(default_factory=list)


@dataclass
class _Reading:
    kind: str
    questions: list
    answers: list


@dataclass
class MatchedQuestion:
    position: int
    label: str
    body_md: str
    max_score: float
    figures: list
    answer_md: str
    book_pages: list


@dataclass
class Extraction:
    questions: list
    warnings: list


def _parse(data: dict, page: RenderedPage) -> _Reading:
    kind = data.get("page_kind")
    if kind not in PAGE_KINDS:
        raise ValueError(f"unknown page_kind {kind!r}")
    questions = []
    for q in data.get("questions") or []:
        label, body = normalize_label(q.get("label")), str(q.get("body_md") or "").strip()
        if not label or not body:
            raise ValueError("a question without label or text")
        figures = [Figure(page.index, page.source, list(f["bbox"]))
                   for f in (q.get("figures") or [])
                   if isinstance(f, dict) and isinstance(f.get("bbox"), list) and len(f["bbox"]) == 4]
        questions.append(_Question(label, body, to_number(q.get("max_score")), figures))
    answers = []
    for a in data.get("answers") or []:
        label, text = normalize_label(a.get("label")), str(a.get("answer_md") or "").strip()
        if not label or not text:
            raise ValueError("an answer without label or text")
        pages = [int(n) for n in (to_number(p) for p in (a.get("pages") or [])) if n and n > 0]
        answers.append(_Answer(label, text, pages))
    return _Reading(kind, questions, answers)


def _merge_by_label(items, merge):
    out, index = [], {}
    for item in items:
        if item.label in index:
            merge(out[index[item.label]], item)
        else:
            index[item.label] = len(out)
            out.append(item)
    return out


def _merge_question(a: _Question, b: _Question) -> None:
    a.body_md = f"{a.body_md}\n\n{b.body_md}"
    a.figures += b.figures
    if a.max_score is None:
        a.max_score = b.max_score


def _merge_answer(a: _Answer, b: _Answer) -> None:
    a.answer_md = f"{a.answer_md}\n\n{b.answer_md}"
    a.pages += [p for p in b.pages if p not in a.pages]


def _match(questions, answers: dict, total_score: float) -> Extraction:
    warnings, out = [], []
    for position, q in enumerate(questions, start=1):
        ans = answers.get(q.label)
        if ans is None:
            warnings.append(f"سؤال {q.label}: پاسخی در راهنمای تصحیح پیدا نشد.")
        if q.max_score is None:
            warnings.append(f"سؤال {q.label}: بارم خوانده نشد.")
        out.append(MatchedQuestion(position, q.label, q.body_md, q.max_score or 0.0, q.figures,
                                   ans.answer_md if ans else "", list(ans.pages) if ans else []))
    labels = {q.label for q in questions}
    warnings += [f"پاسخ {label}: سؤالی با این شماره پیدا نشد." for label in answers if label not in labels]
    total = sum(m.max_score for m in out)
    if abs(total - total_score) > 1e-6:
        warnings.append(f"جمع بارم‌ها {total:g} است، نه {total_score:g}.")
    return Extraction(out, warnings)


def extract_exam(pages: list[RenderedPage], read_page: Callable[[RenderedPage], dict],
                 total_score: float = 20.0) -> Extraction:
    readings, warnings = [], []
    for page in pages:
        where = f"{_SOURCE_FA.get(page.source, 'فایل')} صفحهٔ {page.index + 1}"
        try:
            reading = _parse(read_page(page), page)
        except Exception as exc:   # one bad page must not lose the rest of the exam
            warnings.append(f"{where}: خوانده نشد ({exc}).")
            continue
        if {page.source, reading.kind} == {"questions", "key"}:   # a guide page in the question file, or vice versa
            warnings.append(f"{where}: نوع صفحه با فایل جور نیست ({reading.kind}).")
        readings.append(reading)
    questions = _merge_by_label([q for r in readings if r.kind == "questions" for q in r.questions],
                                _merge_question)
    answers = {a.label: a for a in _merge_by_label(
        [a for r in readings if r.kind == "key" for a in r.answers], _merge_answer)}
    result = _match(questions, answers, total_score)
    result.warnings = warnings + result.warnings
    return result
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_extract.py backend/tests/test_image_reading_service.py -v`
Expected: all PASS. The second file checks that `vision.py` still works for the tutor.

- [ ] **Step 8: Commit**

```bash
git add ai/rag/vision.py ai/config/prompts.yaml ai/ingest/final_exam_pages.py ai/ingest/final_exam_extract.py backend/tests/test_final_exam_extract.py
git commit -m "feat(final-exam): render exam PDFs, read pages with vision, match answers"
```

---

### Task 6: Ingest — textbook refs, explanations, saving the draft, CLI

**Files:**
- Create: `ai/ingest/final_exam_refs.py`
- Create: `ai/ingest/final_exam_explain.py`
- Create: `backend/app/services/final_exam_ingest.py`
- Create: `backend/scripts/ingest_final_exam.py`
- Test: `backend/tests/test_final_exam_ingest.py`

**Interfaces:**
- Consumes:
  - From Task 5: `MatchedQuestion`, `Extraction`, `RenderedPage`, `render_pdf`, `crop_figure`, `extract_exam`, `read_page_json`, prompts `final_exam.page` and `final_exam.explanation_system`.
  - From Task 1: the models. From Task 2: `figures_dir()`.
  - Existing code: `ai.config.books.get_books_meta()`, `ai.config.subjects.get_subject_record()`, `ai.index.vector_store.get_store()` / `ChromaStore.get_payloads(where=…)`, `ai.rag.retrieve.retrieve_multi()`, `ai.rag.clients.chat()`.
- Produces:
  - `Enrichment(chapter, textbook_refs, explanation_md, warnings)`
  - `enrich(q, *, subject, grade, store, explain, book=None) -> Enrichment`
  - `write_explanation(q, chunks, chat_fn=None) -> str | None`
  - `ExamMeta(...)`
  - `IngestRefused(RuntimeError)`
  - `save_draft(db, meta, extraction, enrichments, pages, *, force=False, crop=crop_figure) -> FinalExam`
  - CLI `python -m backend.scripts.ingest_final_exam …`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_final_exam_ingest.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""From matched questions to a reviewed-later draft: textbook refs, grounded
explanations, figure crops and the replace/refuse rules on re-ingest."""
import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ai.ingest.final_exam_extract import Extraction, Figure, MatchedQuestion
from ai.ingest.final_exam_pages import RenderedPage
from ai.ingest.final_exam_refs import Enrichment, enrich
from backend.app.config import settings
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.final_exam import FinalExam
from backend.app.services.final_exam_ingest import ExamMeta, IngestRefused, save_draft

BOOK = {"book_id": "shimi_12", "book": "شیمی ۳", "grade": "12", "printed_offset": 9}


class FakeStore:
    def __init__(self, by_page):
        self.by_page = by_page
        self.wheres = []

    def get_payloads(self, ids=None, where=None):
        self.wheres.append(where)
        page = where["$and"][1]["page_start"]
        return self.by_page.get(page, [])


def _q(pages=(40,), answer="پاسخ"):
    return MatchedQuestion(1, "1", "سؤال", 20.0, [], answer, list(pages))


# ---- enrich ---------------------------------------------------------------
def test_refs_come_from_the_guides_own_page_citations():
    store = FakeStore({49: [{"chapter": "2", "normalized_text": "متن ص ۴۰", "page_start": 49}]})
    seen = {}
    def explain(q, chunks):
        seen["chunks"] = chunks
        return "حل"
    en = enrich(_q(), subject="chemistry", grade=12, store=store, explain=explain, book=BOOK)
    assert store.wheres == [{"$and": [{"book_id": "shimi_12"}, {"page_start": 49}]}]
    assert en.chapter == 2
    assert en.textbook_refs == [{"book": "شیمی ۳", "grade": 12, "chapter": 2, "page": 40}]
    assert en.explanation_md == "حل" and seen["chunks"][0]["normalized_text"] == "متن ص ۴۰"
    assert en.warnings == []


def test_no_book_text_means_no_explanation_and_a_warning():
    en = enrich(_q(), subject="chemistry", grade=12, store=FakeStore({}),
                explain=lambda q, c: pytest.fail("must not explain without text"), book=BOOK)
    assert en.explanation_md is None
    assert any("توضیح ساخته نشد" in w for w in en.warnings)


def test_unknown_book_is_a_warning():
    en = enrich(_q(), subject="hesaban", grade=12, store=None, explain=lambda q, c: "x")
    assert en.textbook_refs == [] and en.explanation_md is None
    assert any("کتاب این درس" in w for w in en.warnings)


def test_an_llm_failure_is_a_warning_not_a_crash():
    store = FakeStore({49: [{"chapter": "2", "normalized_text": "متن", "page_start": 49}]})
    def boom(q, chunks):
        raise OSError("gateway down")
    en = enrich(_q(), subject="chemistry", grade=12, store=store, explain=boom, book=BOOK)
    assert en.explanation_md is None
    assert any("gateway down" in w for w in en.warnings)


# ---- save_draft ---------------------------------------------------------------
@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


META = ExamMeta(subject="chemistry", title_fa="شیمی ۳", grade=12, tracks=["tajrobi", "riazi"],
                session_label="خرداد ۱۴۰۳", year=1403, duration_minutes=120, total_score=20.0)


def _extraction():
    q = MatchedQuestion(1, "1", "سؤال", 20.0, [Figure(0, "questions", [0.1, 0.1, 0.4, 0.4])], "پاسخ", [40])
    return Extraction([q], ["هشدار استخراج"])


def _pages():
    return [RenderedPage(0, "questions", Image.new("RGB", (100, 100), "white"))]


def _enrichments():
    return {1: Enrichment(2, [{"book": "شیمی ۳", "grade": 12, "chapter": 2, "page": 40}], "حل", ["هشدار توضیح"])}


def test_save_draft_writes_exam_questions_figures_and_warnings(db, tmp_path):
    exam = save_draft(db, META, _extraction(), _enrichments(), _pages())
    assert exam.status == "draft" and exam.tracks == ["tajrobi", "riazi"]
    (q,) = exam.questions
    assert (q.chapter, q.explanation_md, q.review_status) == (2, "حل", "draft")
    assert q.figures == ["q1-1.png"] and (tmp_path / exam.id / "q1-1.png").exists()
    assert exam.ingest_warnings == ["هشدار استخراج", "هشدار توضیح"]


def test_reingest_replaces_the_draft(db):
    first = save_draft(db, META, _extraction(), _enrichments(), _pages())
    second = save_draft(db, META, _extraction(), _enrichments(), _pages())
    assert db.get(FinalExam, first.id) is None
    assert db.query(FinalExam).count() == 1 and second.status == "draft"


def test_reingest_over_a_published_exam_needs_force_and_archives_it(db):
    first = save_draft(db, META, _extraction(), _enrichments(), _pages())
    first.status = "published"
    db.commit()
    with pytest.raises(IngestRefused):
        save_draft(db, META, _extraction(), _enrichments(), _pages())
    save_draft(db, META, _extraction(), _enrichments(), _pages(), force=True)
    assert db.get(FinalExam, first.id).status == "archived"


def test_a_failed_crop_is_a_warning(db):
    def bad_crop(page, bbox, out):
        raise ValueError("empty figure box")
    exam = save_draft(db, META, _extraction(), _enrichments(), _pages(), crop=bad_crop)
    assert exam.questions[0].figures == []
    assert any("شکل 1" in w for w in exam.ingest_warnings)


# ---- CLI ----------------------------------------------------------------------
def test_cli_rejects_questions_without_key():
    from backend.scripts.ingest_final_exam import main
    with pytest.raises(SystemExit):
        main(["--questions", "q.pdf", "--subject", "chemistry", "--title", "شیمی ۳",
              "--tracks", "riazi", "--session", "خرداد ۱۴۰۳", "--year", "1403"])


def test_cli_rejects_an_unknown_track():
    from backend.scripts.ingest_final_exam import main
    with pytest.raises(SystemExit):
        main(["--combined", "x.pdf", "--subject", "chemistry", "--title", "شیمی ۳",
              "--tracks", "art", "--session", "خرداد ۱۴۰۳", "--year", "1403"])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_ingest.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ai.ingest.final_exam_refs'`

- [ ] **Step 3: Write refs and enrichment**

```python
# ai/ingest/final_exam_refs.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tie each final exam question to the textbook: chapter, page refs, and the
book text its explanation is allowed to use.

The official correction guide cites pages itself («ص ۴۰»), so those win; RAG
search is only the fallback for an answer with no citation. Printed page N
lives at PDF page N + printed_offset — chunks are keyed by the PDF page."""
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Optional

from ai.config.books import get_books_meta
from ai.config.subjects import get_subject_record


@dataclass
class Enrichment:
    chapter: Optional[int]
    textbook_refs: list
    explanation_md: Optional[str]
    warnings: list = field(default_factory=list)


def book_for(subject_en: str, grade: int) -> Optional[dict]:
    record = get_subject_record(subject_en)
    if record is None:
        return None
    for book in get_books_meta():
        if (book.get("subject") == record["subject"] and str(book.get("grade")) == str(grade)
                and book.get("is_official", True)):
            return book
    return None


def collection_for(subject_en: str) -> Optional[str]:
    record = get_subject_record(subject_en)
    return record["collection"] if record else None


def _chunks_on_pages(store, book: dict, printed_pages: list[int]) -> list[dict]:
    offset = book.get("printed_offset")
    if offset is None:
        return []
    out = []
    for page in printed_pages:
        out += store.get_payloads(where={"$and": [{"book_id": book["book_id"]},
                                                  {"page_start": page + offset}]})
    return out


def _search(store, book: dict, query: str, collection: Optional[str]) -> list[dict]:
    from ai.rag.retrieve import retrieve_multi
    hits = retrieve_multi([query], store, query, k=5, where={"book_id": book["book_id"]},
                          collection=collection)
    return [h["payload"] for h in hits]


def _chapter_of(chunks: list[dict]) -> Optional[int]:
    chapters = [int(c["chapter"]) for c in chunks if str(c.get("chapter", "")).isdigit()]
    return Counter(chapters).most_common(1)[0][0] if chapters else None


def enrich(q, *, subject: str, grade: int, store, explain: Callable,
           book: Optional[dict] = None) -> Enrichment:
    book = book or book_for(subject, grade)
    if book is None:
        return Enrichment(None, [], None, [
            f"سؤال {q.label}: کتاب این درس در corpus نیست؛ ارجاع و توضیح ساخته نشد."])
    warnings = []
    if q.book_pages:
        pages = list(q.book_pages)
        chunks = _chunks_on_pages(store, book, pages)
        if not chunks:
            warnings.append(f"سؤال {q.label}: صفحه‌های {pages} در corpus پیدا نشد.")
    else:
        chunks = _search(store, book, q.body_md, collection_for(subject))
        offset = book.get("printed_offset") or 0
        pages = sorted({int(c["page_start"]) - offset for c in chunks
                        if c.get("page_start") and int(c["page_start"]) - offset > 0})
    chapter = _chapter_of(chunks)
    refs = [{"book": book["book"], "grade": int(book["grade"]), "chapter": chapter, "page": p}
            for p in pages]
    explanation = None
    if chunks and q.answer_md:
        try:
            explanation = explain(q, chunks)
        except Exception as exc:   # gateway down, cut-off answer: the draft still lands
            warnings.append(f"سؤال {q.label}: ساخت توضیح شکست خورد ({exc}).")
    if explanation is None:
        warnings.append(f"سؤال {q.label}: توضیح ساخته نشد (متن کتاب یا پاسخ رسمی نبود).")
    return Enrichment(chapter, refs, explanation, warnings)
```

```python
# ai/ingest/final_exam_explain.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One grounded step-by-step explanation per question, written once at ingest
time and reviewed by staff — never generated per learner."""
from typing import Callable, Optional

from ai.config.prompts import get_prompt


def write_explanation(q, chunks: list[dict], chat_fn: Optional[Callable] = None) -> Optional[str]:
    if chat_fn is None:
        from ai.rag.clients import chat as chat_fn
    book_text = "\n\n---\n\n".join(
        (c.get("normalized_text") or c.get("text") or "").strip() for c in chunks[:8])
    user = (f"## سؤال\n{q.body_md}\n\n## پاسخ رسمی (راهنمای تصحیح)\n{q.answer_md}\n\n"
            f"## متن کتاب درسی\n{book_text}")
    text = chat_fn([{"role": "system", "content": get_prompt("final_exam.explanation_system")},
                    {"role": "user", "content": user}],
                   max_tokens=1800, temperature=0.2, strict=True)
    return (text or "").strip() or None
```

- [ ] **Step 4: Write `save_draft`**

```python
# backend/app/services/final_exam_ingest.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persist one ingested exam as a DRAFT (spec «Pipeline استخراج», step 6).

At most one non-archived exam per (subject, grade, session_label, tracks):
re-ingesting replaces a draft outright, and refuses to touch a published one
unless forced — then the published one is archived, never deleted, because
learners' attempts point at it."""
import os
import shutil
from dataclasses import dataclass
from typing import Callable

from sqlalchemy.orm import Session

from ai.ingest.final_exam_pages import crop_figure
from ai.ingest.final_exam_refs import Enrichment
from backend.app.models.final_exam import FinalExam, FinalExamQuestion
from backend.app.services.final_exam_service import figures_dir


@dataclass
class ExamMeta:
    subject: str
    title_fa: str
    grade: int
    tracks: list
    session_label: str
    year: int
    duration_minutes: int = 120
    total_score: float = 20.0
    source_questions_pdf: str = ""
    source_key_pdf: str = ""


class IngestRefused(RuntimeError):
    pass


def save_draft(db: Session, meta: ExamMeta, extraction, enrichments: dict, pages: list, *,
               force: bool = False, crop: Callable = crop_figure) -> FinalExam:
    same = [e for e in db.query(FinalExam).filter(
                FinalExam.subject == meta.subject, FinalExam.grade == meta.grade,
                FinalExam.session_label == meta.session_label,
                FinalExam.status != "archived").all()
            if sorted(e.tracks or []) == sorted(meta.tracks)]
    for old in same:
        if old.status == "published":
            if not force:
                raise IngestRefused(f"این امتحان منتشر شده است ({old.id}). برای جایگزینی "
                                    f"--force بده؛ نسخهٔ قبلی بایگانی می‌شود.")
            old.status = "archived"
        else:
            shutil.rmtree(os.path.join(figures_dir(), old.id), ignore_errors=True)
            db.delete(old)
    db.flush()

    exam = FinalExam(subject=meta.subject, title_fa=meta.title_fa, grade=meta.grade,
                     tracks=list(meta.tracks), session_label=meta.session_label, year=meta.year,
                     duration_minutes=meta.duration_minutes, total_score=meta.total_score,
                     status="draft", source_questions_pdf=meta.source_questions_pdf,
                     source_key_pdf=meta.source_key_pdf)
    db.add(exam)
    db.flush()                      # exam.id names the figures folder
    by_key = {(p.source, p.index): p for p in pages}
    warnings = list(extraction.warnings)
    for m in extraction.questions:
        en = enrichments.get(m.position) or Enrichment(None, [], None, [])
        warnings += en.warnings
        names = []
        for n, fig in enumerate(m.figures, start=1):
            name = f"q{m.position}-{n}.png"
            try:
                crop(by_key.get((fig.source, fig.page_index)), fig.bbox,
                     os.path.join(figures_dir(), exam.id, name))
                names.append(name)
            except (ValueError, AttributeError, OSError) as exc:
                warnings.append(f"سؤال {m.label}: شکل {n} بریده نشد ({exc}).")
        exam.questions.append(FinalExamQuestion(
            position=m.position, label=m.label, body_md=m.body_md, figures=names,
            max_score=m.max_score, official_answer_md=m.answer_md,
            explanation_md=en.explanation_md, textbook_refs=en.textbook_refs,
            chapter=en.chapter, review_status="draft"))
    exam.ingest_warnings = warnings
    db.commit()
    return exam
```

- [ ] **Step 5: Write the CLI**

```python
# backend/scripts/ingest_final_exam.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ingest ONE official final exam as a draft for staff review.

Lives under backend/ (not ai/cli/) because it writes the backend DB; ai/ must
not import backend/. Sources and their URLs: ai/books/final_exams/manifest.json.

    python -m backend.scripts.ingest_final_exam \
      --questions ai/books/final_exams/12/1403-khordad/chemistry-question.pdf \
      --key ai/books/final_exams/12/1403-khordad/chemistry-key.pdf \
      --subject chemistry --title "شیمی ۳" --tracks riazi,tajrobi \
      --session "خرداد ۱۴۰۳" --year 1403 --duration 120

    # 1401–1402 papers: one PDF holds questions and guide
    python -m backend.scripts.ingest_final_exam --combined .../chemistry-both.pdf ...
"""
import argparse
import json
import sys
from dataclasses import asdict

from backend.app.models.final_exam import TRACKS


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Ingest one final exam as a DRAFT.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--questions", help="question PDF (needs --key)")
    src.add_argument("--combined", help="one PDF with questions and the correction guide")
    p.add_argument("--key", help="correction-guide PDF")
    p.add_argument("--subject", required=True, help="subject_en, e.g. chemistry")
    p.add_argument("--title", required=True, help="Persian title, e.g. «شیمی ۳»")
    p.add_argument("--grade", type=int, default=12)
    p.add_argument("--tracks", required=True, help="comma-separated: " + ",".join(TRACKS))
    p.add_argument("--session", required=True, help="e.g. «خرداد ۱۴۰۳»")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--total-score", type=float, default=20.0)
    p.add_argument("--force", action="store_true", help="archive a published copy and replace it")
    p.add_argument("--dry-run", action="store_true", help="print the extraction, write nothing")
    a = p.parse_args(argv)
    if a.questions and not a.key:
        p.error("--questions needs --key")
    tracks = [t.strip() for t in a.tracks.split(",") if t.strip()]
    unknown = [t for t in tracks if t not in TRACKS]
    if not tracks or unknown:
        p.error(f"unknown track(s): {unknown or tracks}; allowed: {', '.join(TRACKS)}")

    # Heavy imports after argument checks so --help and bad args stay instant.
    from ai.config.prompts import get_prompt
    from ai.index.vector_store import get_store
    from ai.ingest.final_exam_explain import write_explanation
    from ai.ingest.final_exam_extract import extract_exam
    from ai.ingest.final_exam_pages import render_pdf
    from ai.ingest.final_exam_refs import collection_for, enrich
    from ai.rag.vision import read_page_json
    from backend.app.database import SessionLocal, init_db
    from backend.app.services.final_exam_ingest import ExamMeta, IngestRefused, save_draft

    pages = (render_pdf(a.combined, "combined") if a.combined
             else render_pdf(a.questions, "questions") + render_pdf(a.key, "key"))
    prompt = get_prompt("final_exam.page")
    print(f"reading {len(pages)} page(s) with vision…", file=sys.stderr)
    extraction = extract_exam(pages, lambda page: read_page_json(page.png(), prompt), a.total_score)
    collection = collection_for(a.subject)
    store = get_store(collection) if collection else None
    enrichments = {m.position: enrich(m, subject=a.subject, grade=a.grade, store=store,
                                      explain=write_explanation)
                   for m in extraction.questions}
    if a.dry_run:
        print(json.dumps({"questions": [asdict(m) for m in extraction.questions],
                          "enrichments": {k: asdict(v) for k, v in enrichments.items()},
                          "warnings": extraction.warnings}, ensure_ascii=False, indent=1))
        return 0

    meta = ExamMeta(subject=a.subject, title_fa=a.title, grade=a.grade, tracks=tracks,
                    session_label=a.session, year=a.year, duration_minutes=a.duration,
                    total_score=a.total_score,
                    source_questions_pdf=a.combined or a.questions, source_key_pdf=a.key or "")
    init_db()
    db = SessionLocal()
    try:
        exam = save_draft(db, meta, extraction, enrichments, pages, force=a.force)
    except IngestRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    finally:
        db.close()
    print(f"draft exam {exam.id}: {len(exam.questions)} question(s)")
    for w in exam.ingest_warnings:
        print(f"  ! {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

If `backend/scripts/` has no `__init__.py`, create an empty one so `python -m backend.scripts.ingest_final_exam` and the test import both work. Check with `ls backend/scripts/__init__.py`.

- [ ] **Step 6: Run tests to verify they pass**

Run: `venv/bin/python -m pytest backend/tests/test_final_exam_ingest.py backend/tests/test_final_exam_extract.py -v`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add ai/ingest/final_exam_refs.py ai/ingest/final_exam_explain.py backend/app/services/final_exam_ingest.py backend/scripts/ingest_final_exam.py backend/tests/test_final_exam_ingest.py
git add backend/scripts/__init__.py 2>/dev/null || true
git commit -m "feat(final-exam): textbook refs, grounded explanations and the ingest CLI"
```

---
### Task 7: Frontend API client, pure mappers, mapping checks

**Files:**
- Create: `front/curve/src/shared/api/finalExamApi.ts`
- Create: `front/curve/src/shared/api/finalExamMappers.ts`
- Modify: `front/curve/src/utils/storage.ts` (add the track preference helpers)
- Modify: `front/curve/scripts/api-mapping-check.ts` (imports at the top, checks before the final `console.log`)

**Interfaces:**
- Consumes (Task 3): the HTTP routes and the camelCase shapes in `backend/app/schemas/final_exam.py`.
- Produces:
  - **Types:** `Track`, `TextbookRef`, `FinalExamAnswer`, `AttemptQuestion`, `FinalExamAttempt`, `CatalogExam`, `CatalogSubject`, `FinalExamCatalog`
  - **API calls:**
    - `getFinalExamCatalog(track: Track | null)`
    - `startExamAttempt(examId)`
    - `startChapterAttempt(subject, chapter)`
    - `getAttempt(id)`
    - `finishAttempt(id)`
    - `revealAnswer(id, questionId)`
    - `saveScores(id, scores)`
    - `fetchFigureBlobUrl(path): Promise<string>`
  - **Mappers:**
    - `scoreSteps(max)`, `formatScore(n)`
    - `attemptProgress(a)`, `canReveal(a)`, `examBadge(e)`
    - `parseServerTime(s)`, `remainingSeconds(startedAt, minutes, now)`, `formatClock(sec)`
    - `refLabel(ref)`, `TRACK_LABELS`, `isTrack(v)`
  - **Storage:** `getFinalExamTrack(): Track | null` and `saveFinalExamTrack(t: Track | null)`

- [ ] **Step 1: Write the failing checks**

Add to the imports at the top of `scripts/api-mapping-check.ts`:

```ts
import {
  scoreSteps, formatScore, attemptProgress, canReveal, examBadge, parseServerTime,
  remainingSeconds, formatClock, refLabel, isTrack,
} from '../src/shared/api/finalExamMappers.ts'
```

Add before the final `console.log(...)`:

```ts
// ---- final exam bank ---------------------------------------------------------
const feAttempt = (over: Record<string, unknown> = {}) => ({
  id: 'a1', mode: 'exam', examId: 'e1', titleFa: 'شیمی ۳', sessionLabel: 'خرداد ۱۴۰۳',
  subject: 'chemistry', chapter: null, durationMinutes: 120,
  startedAt: '2026-10-06T08:00:00', finishedAt: null, gradedAt: null,
  totalScore: 0, maxTotal: 2.5,
  questions: [
    { id: 'q1', label: '1', bodyMd: 'x', figures: [], maxScore: 1.25, revealed: true, selfScore: 0.75, answer: null },
    { id: 'q2', label: '2', bodyMd: 'y', figures: [], maxScore: 1.25, revealed: false, selfScore: null, answer: null },
  ],
  ...over,
}) as unknown as Parameters<typeof attemptProgress>[0]

check('final exam: score steps are quarter points from 0 to max', () => {
  assert.deepEqual(scoreSteps(1.25), [0, 0.25, 0.5, 0.75, 1, 1.25])
  assert.deepEqual(scoreSteps(0), [0])
})

check('final exam: formatScore drops trailing zeros', () => {
  assert.equal(formatScore(2), '2')
  assert.equal(formatScore(1.75), '1.75')
  assert.equal(formatScore(0.5), '0.5')
})

check('final exam: progress counts revealed and scored questions', () => {
  assert.deepEqual(attemptProgress(feAttempt()), { revealed: 1, scored: 1, total: 2, allScored: false })
})

check('final exam: answers open after finish in exam mode, always in chapter mode', () => {
  assert.equal(canReveal(feAttempt()), false)
  assert.equal(canReveal(feAttempt({ finishedAt: '2026-10-06T09:00:00' })), true)
  assert.equal(canReveal(feAttempt({ mode: 'chapter' })), true)
})

check('final exam: card badge', () => {
  const e = { isFree: false, locked: true } as Parameters<typeof examBadge>[0]
  assert.equal(examBadge(e), 'locked')
  assert.equal(examBadge({ ...e, locked: false }), 'open')
  assert.equal(examBadge({ ...e, isFree: true, locked: false }), 'free')
})

// Review Focus 2: SQLite returns naive UTC; reading it as local time would put
// the countdown 3½ hours off for a learner in Tehran.
check('final exam: a server time without a zone is UTC', () => {
  assert.equal(parseServerTime('2026-10-06T08:00:00'), Date.UTC(2026, 9, 6, 8, 0, 0))
  assert.equal(parseServerTime('2026-10-06T08:00:00.123456'), Date.UTC(2026, 9, 6, 8, 0, 0, 123))
  assert.equal(parseServerTime('2026-10-06T08:00:00Z'), Date.UTC(2026, 9, 6, 8, 0, 0))
  assert.equal(parseServerTime('2026-10-06T11:30:00+03:30'), Date.UTC(2026, 9, 6, 8, 0, 0))
})

check('final exam: countdown and clock', () => {
  const start = '2026-10-06T08:00:00'
  assert.equal(remainingSeconds(start, 120, Date.UTC(2026, 9, 6, 9, 59, 30)), 30)
  assert.equal(remainingSeconds(start, 120, Date.UTC(2026, 9, 6, 11, 0, 0)), 0)
  assert.equal(formatClock(30), '00:30')
  assert.equal(formatClock(3725), '1:02:05')
})

check('final exam: textbook ref label and track guard', () => {
  assert.equal(refLabel({ book: 'شیمی ۳', grade: 12, chapter: 2, page: 40 }), 'شیمی ۳، فصل ۲، ص ۴۰')
  assert.equal(refLabel({ book: 'شیمی ۳', grade: 12, chapter: null, page: 7 }), 'شیمی ۳، ص ۷')
  assert.equal(isTrack('tajrobi'), true)
  assert.equal(isTrack('art'), false)
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd front/curve && pnpm test:api`
Expected: FAIL with `Cannot find module '…/finalExamMappers.ts'`

- [ ] **Step 3: Write the API client**

```ts
// front/curve/src/shared/api/finalExamApi.ts
import { apiFetch, BASE } from './client'
import { getToken } from '../../utils/storage'

/**
 * Typed client for /api/final-exams. Mirrors `backend/app/schemas/final_exam.py`
 * field for field. Official answers only ever arrive through `revealAnswer` or an
 * attempt whose question is already revealed — the server enforces it.
 */
export type Track = 'riazi' | 'tajrobi' | 'ensani'

export interface TextbookRef { book: string; grade: number; chapter: number | null; page: number }

export interface FinalExamAnswer {
  officialAnswerMd: string
  explanationMd: string | null
  textbookRefs: TextbookRef[]
}

export interface AttemptQuestion {
  id: string
  label: string
  bodyMd: string
  /** API paths (`/api/final-exams/figures/...`), fetched with the token — see fetchFigureBlobUrl. */
  figures: string[]
  maxScore: number
  revealed: boolean
  selfScore: number | null
  answer: FinalExamAnswer | null
}

export interface FinalExamAttempt {
  id: string
  mode: 'exam' | 'chapter'
  examId: string | null
  titleFa: string
  sessionLabel: string | null
  subject: string
  chapter: number | null
  durationMinutes: number | null
  startedAt: string
  finishedAt: string | null
  gradedAt: string | null
  totalScore: number
  maxTotal: number
  questions: AttemptQuestion[]
}

export interface CatalogExam {
  id: string
  sessionLabel: string
  year: number
  durationMinutes: number
  totalScore: number
  questionCount: number
  isFree: boolean
  locked: boolean
  tracks: string[]
  lastAttempt: { id: string; totalScore: number; gradedAt: string | null } | null
}

export interface CatalogSubject {
  subject: string
  titleFa: string
  exams: CatalogExam[]
  chapters: { chapter: number; questionCount: number }[]
}

export interface FinalExamCatalog { subjects: CatalogSubject[] }

const authHeader = (): Record<string, string> => ({ Authorization: `Bearer ${getToken() ?? ''}` })
const P = '/api/final-exams'

export const getFinalExamCatalog = (track: Track | null) =>
  apiFetch<FinalExamCatalog>(`${P}/catalog${track ? `?track=${track}` : ''}`, { headers: authHeader() })

/** A paid exam's first open is the one charged call; a 402 opens the upgrade sheet by itself. */
export const startExamAttempt = (examId: string) =>
  apiFetch<FinalExamAttempt>(`${P}/${examId}/attempts`, { method: 'POST', headers: authHeader() })

export const startChapterAttempt = (subject: string, chapter: number) =>
  apiFetch<FinalExamAttempt>(`${P}/chapter-attempts`, {
    method: 'POST', body: JSON.stringify({ subject, chapter }), headers: authHeader(),
  })

export const getAttempt = (id: string) =>
  apiFetch<FinalExamAttempt>(`${P}/attempts/${id}`, { headers: authHeader() })

export const finishAttempt = (id: string) =>
  apiFetch<FinalExamAttempt>(`${P}/attempts/${id}/finish`, { method: 'POST', headers: authHeader() })

export const revealAnswer = (id: string, questionId: string) =>
  apiFetch<FinalExamAnswer>(`${P}/attempts/${id}/questions/${questionId}/reveal`, {
    method: 'POST', headers: authHeader(),
  })

export const saveScores = (id: string, scores: Record<string, number>) =>
  apiFetch<FinalExamAttempt>(`${P}/attempts/${id}/scores`, {
    method: 'PUT', body: JSON.stringify({ scores }), headers: authHeader(),
  })

/** `<img src>` cannot carry the bearer token, so figures come down as blobs. Caller revokes. */
export async function fetchFigureBlobUrl(path: string): Promise<string> {
  const res = await fetch(BASE + path, { headers: authHeader() })
  if (!res.ok) throw new Error(`figure ${res.status}`)
  return URL.createObjectURL(await res.blob())
}
```

- [ ] **Step 4: Write the mappers**

These are pure, and import types only, so `node scripts/api-mapping-check.ts` can load them without Vite.

```ts
// front/curve/src/shared/api/finalExamMappers.ts
import type { CatalogExam, FinalExamAttempt, TextbookRef, Track } from './finalExamApi'

export const SCORE_STEP = 0.25

const FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹'
const fa = (v: string | number) => String(v).replace(/[0-9]/g, (d) => FA_DIGITS[Number(d)])

export const TRACK_LABELS: Record<Track, string> = { riazi: 'ریاضی', tajrobi: 'تجربی', ensani: 'انسانی' }

export const isTrack = (v: unknown): v is Track => v === 'riazi' || v === 'tajrobi' || v === 'ensani'

/** Every self-score a question allows: 0, 0.25, … up to its بارم. */
export function scoreSteps(max: number): number[] {
  const n = Math.round(max / SCORE_STEP)
  return Array.from({ length: n + 1 }, (_, i) => i * SCORE_STEP)
}

export const formatScore = (n: number): string => String(Math.round(n * 100) / 100)

export function attemptProgress(a: FinalExamAttempt) {
  const revealed = a.questions.filter((q) => q.revealed).length
  const scored = a.questions.filter((q) => q.selfScore !== null).length
  return { revealed, scored, total: a.questions.length, allScored: scored === a.questions.length }
}

export const canReveal = (a: FinalExamAttempt): boolean => a.mode === 'chapter' || a.finishedAt !== null

export function examBadge(e: Pick<CatalogExam, 'isFree' | 'locked'>): 'free' | 'locked' | 'open' {
  if (e.isFree) return 'free'
  return e.locked ? 'locked' : 'open'
}

/** The backend stores naive UTC (SQLite drops the zone). A bare timestamp is UTC, not local. */
export function parseServerTime(s: string): number {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(s)
  const trimmed = s.replace(/(\.\d{3})\d+/, '$1')   // microseconds -> milliseconds
  return Date.parse(hasZone ? trimmed : `${trimmed}Z`)
}

export function remainingSeconds(startedAt: string, durationMinutes: number, now: number): number {
  const end = parseServerTime(startedAt) + durationMinutes * 60_000
  return Math.max(0, Math.round((end - now) / 1000))
}

export function formatClock(totalSeconds: number): string {
  const h = Math.floor(totalSeconds / 3600)
  const m = Math.floor((totalSeconds % 3600) / 60)
  const s = totalSeconds % 60
  const two = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${two(m)}:${two(s)}`
}

export function refLabel(r: TextbookRef): string {
  return r.chapter ? `${r.book}، فصل ${fa(r.chapter)}، ص ${fa(r.page)}` : `${r.book}، ص ${fa(r.page)}`
}
```

- [ ] **Step 5: Add the track preference to storage**

Append to `front/curve/src/utils/storage.ts`. These reuse the file's own `safeGet`/`safeSet`, which already wrap storage access in try/catch.

```ts
const FINAL_EXAM_TRACK_KEY = 'ta.finalExam.track'

/** The رشته chip last picked on the final exam page — a per-device convenience only. */
export const getFinalExamTrack = (): 'riazi' | 'tajrobi' | 'ensani' | null => {
  const v = safeGet(localStorage, FINAL_EXAM_TRACK_KEY)
  return v === 'riazi' || v === 'tajrobi' || v === 'ensani' ? v : null
}
export const saveFinalExamTrack = (t: 'riazi' | 'tajrobi' | 'ensani' | null): void =>
  safeSet(localStorage, FINAL_EXAM_TRACK_KEY, t ?? '')
```

- [ ] **Step 6: Run to verify it passes**

Run: `cd front/curve && pnpm test:api && pnpm exec tsc -b`
Expected: `api-mapping check passed (…)` with the new `final exam:` lines, and tsc reports no errors.

- [ ] **Step 7: Commit**

```bash
git add front/curve/src/shared/api/finalExamApi.ts front/curve/src/shared/api/finalExamMappers.ts front/curve/src/utils/storage.ts front/curve/scripts/api-mapping-check.ts
git commit -m "feat(final-exam): frontend API client and mappers"
```

---

### Task 8: Frontend pages, route, home card

**Files:**
- Create: `front/curve/src/pages/FinalExams/FinalExamsPage.tsx`
- Create: `front/curve/src/pages/FinalExams/FinalExamAttemptPage.tsx`
- Create: `front/curve/src/pages/FinalExams/components/QuestionCard.tsx`
- Create: `front/curve/src/pages/FinalExams/components/ScorePicker.tsx`
- Create: `front/curve/src/pages/FinalExams/components/ExamTimer.tsx`
- Create: `front/curve/src/pages/FinalExams/components/AuthedImage.tsx`
- Create: `front/curve/src/pages/Home/components/FinalExamCard.tsx`
- Modify: `front/curve/src/app/router.tsx`. Add two lazy imports next to `DailyChallengePage` (line 38) and a route block next to the daily-challenge block (around line 159).
- Modify: `front/curve/src/pages/Home/HomePage.tsx`. Render `<FinalExamCard />` right after `<DailyChallengeCard />`, which is around line 66.
- Modify: `front/curve/.env.example`. Add `VITE_FINAL_EXAM_ENABLED=false`.

**Interfaces:**
- Consumes (Task 7): everything in `finalExamApi.ts`, `finalExamMappers.ts`, and the storage helpers.
- Existing code it uses: `MarkdownText` (`children: string`, `variant`), `AppIcon` names (`book`, `lock`, `check`, `chevron`, `target`), `tokens`/`radii`, `toFa`, `ApiError` (`status`, `code`, `message`), `useNavigate`/`useParams`.
- Produces: routes `/app/final-exams` and `/app/final-exams/attempts/:id`.

There is no component test runner in this repo. This task is verified by `tsc -b`, `pnpm lint`, the RTL and theme audits, and driving the pages in the browser (Step 7).

- [ ] **Step 1: Small components**

```tsx
// front/curve/src/pages/FinalExams/components/AuthedImage.tsx
import { useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { fetchFigureBlobUrl } from '../../../shared/api/finalExamApi'
import { tokens } from '../../../theme/tokens'

/** A question figure. Fetched with the bearer token (plain <img src> cannot send it). */
export function AuthedImage({ path, alt }: { path: string; alt: string }) {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let alive = true
    let made: string | null = null
    fetchFigureBlobUrl(path)
      .then((u) => { made = u; if (alive) setUrl(u); else URL.revokeObjectURL(u) })
      .catch(() => { if (alive) setFailed(true) })
    return () => { alive = false; if (made) URL.revokeObjectURL(made) }
  }, [path])
  if (failed) return <Typography sx={{ fontSize: 12, color: tokens.muted }}>تصویر بارگذاری نشد.</Typography>
  if (!url) return <Box sx={{ height: 120, borderRadius: '8px', backgroundColor: tokens.surfaceSunk }} />
  return <Box component="img" src={url} alt={alt} sx={{ maxWidth: '100%', borderRadius: '8px', border: `1px solid ${tokens.border}`, backgroundColor: '#fff' }} />
}
```

```tsx
// front/curve/src/pages/FinalExams/components/ScorePicker.tsx
import { Box, Typography } from '@mui/material'
import { formatScore, scoreSteps } from '../../../shared/api/finalExamMappers'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'

/** Self-grade one question in quarter points, 0 … بارم. */
export function ScorePicker({ max, value, disabled, onPick }: {
  max: number; value: number | null; disabled?: boolean; onPick: (score: number) => void
}) {
  return (
    <Box>
      <Typography sx={{ fontSize: 12, color: tokens.muted, mb: '6px' }}>
        با پاسخ رسمی مقایسه کن؛ چند نمره می‌گیری؟
      </Typography>
      <Box role="radiogroup" aria-label="نمرهٔ خودت" sx={{ display: 'flex', gap: '6px', overflowX: 'auto', pb: '4px' }}>
        {scoreSteps(max).map((s) => {
          const on = value !== null && Math.abs(value - s) < 1e-9
          return (
            <Box key={s} component="button" type="button" role="radio" aria-checked={on}
              disabled={disabled} onClick={() => onPick(s)}
              sx={{
                flex: 'none', minWidth: 44, height: 36, px: '10px', borderRadius: '18px',
                border: `1px solid ${on ? tokens.accent : tokens.border}`,
                backgroundColor: on ? tokens.accent : tokens.surface,
                color: on ? tokens.accentOn : tokens.fg, fontSize: 13, fontWeight: 700,
                cursor: disabled ? 'default' : 'pointer', fontFamily: 'inherit',
              }}>
              {toFa(formatScore(s))}
            </Box>
          )
        })}
      </Box>
    </Box>
  )
}
```

```tsx
// front/curve/src/pages/FinalExams/components/ExamTimer.tsx
import { useEffect, useState } from 'react'
import { Typography } from '@mui/material'
import { formatClock, remainingSeconds } from '../../../shared/api/finalExamMappers'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'

/** Display-only countdown. The answers are on paper, so running out locks nothing. */
export function ExamTimer({ startedAt, durationMinutes }: { startedAt: string; durationMinutes: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [])
  const left = remainingSeconds(startedAt, durationMinutes, now)
  return (
    <Typography role="timer" aria-live="off"
      sx={{ fontSize: 15, fontWeight: 700, color: left === 0 ? tokens.error : tokens.fg, fontVariantNumeric: 'tabular-nums' }}>
      {left === 0 ? 'وقت تمام شد' : toFa(formatClock(left))}
    </Typography>
  )
}
```

- [ ] **Step 2: Question card**

```tsx
// front/curve/src/pages/FinalExams/components/QuestionCard.tsx
import { Box, Button, Typography } from '@mui/material'
import type { AttemptQuestion } from '../../../shared/api/finalExamApi'
import { formatScore, refLabel } from '../../../shared/api/finalExamMappers'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { tokens, radii } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'
import { AuthedImage } from './AuthedImage'
import { ScorePicker } from './ScorePicker'

export function QuestionCard({ question: q, canReveal, busy, onReveal, onScore }: {
  question: AttemptQuestion
  canReveal: boolean
  busy: boolean
  onReveal: () => void
  onScore: (score: number) => void
}) {
  return (
    <Box component="article" className="ta-card"
      sx={{ p: '14px', mb: '12px', backgroundColor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px` }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '8px' }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>
          سؤال {toFa(q.label)}
        </Typography>
        <Typography sx={{ fontSize: 12, color: tokens.muted }}>بارم {toFa(formatScore(q.maxScore))}</Typography>
      </Box>

      <MarkdownText>{q.bodyMd}</MarkdownText>
      {q.figures.map((f, i) => (
        <Box key={f} sx={{ mt: '8px' }}><AuthedImage path={f} alt={`شکل ${toFa(i + 1)} سؤال ${toFa(q.label)}`} /></Box>
      ))}

      {!q.revealed && (
        <Button fullWidth variant="outlined" disabled={!canReveal || busy} onClick={onReveal} sx={{ mt: '12px' }}>
          {canReveal ? 'نمایش جواب' : 'جواب‌ها بعد از پایان امتحان باز می‌شوند'}
        </Button>
      )}

      {q.revealed && q.answer && (
        <Box sx={{ mt: '12px', display: 'grid', gap: '10px' }}>
          <Box sx={{ p: '10px 12px', borderRadius: '10px', backgroundColor: tokens.accentPale }}>
            <Typography sx={{ fontSize: 12, fontWeight: 800, color: tokens.accentStrong, mb: '4px' }}>پاسخ رسمی (راهنمای تصحیح)</Typography>
            <MarkdownText variant="compact">{q.answer.officialAnswerMd}</MarkdownText>
          </Box>
          {q.answer.explanationMd && (
            <Box sx={{ p: '10px 12px', borderRadius: '10px', backgroundColor: tokens.surfaceSunk }}>
              <Typography sx={{ fontSize: 12, fontWeight: 800, color: tokens.fg, mb: '4px' }}>توضیح قدم‌به‌قدم</Typography>
              <MarkdownText variant="compact">{q.answer.explanationMd}</MarkdownText>
            </Box>
          )}
          {q.answer.textbookRefs.length > 0 && (
            <Typography sx={{ fontSize: 12, color: tokens.muted }}>
              کتاب درسی: {q.answer.textbookRefs.map(refLabel).join(' · ')}
            </Typography>
          )}
          <ScorePicker max={q.maxScore} value={q.selfScore} disabled={busy} onPick={onScore} />
        </Box>
      )}
    </Box>
  )
}
```

- [ ] **Step 3: Attempt page**

```tsx
// front/curve/src/pages/FinalExams/FinalExamAttemptPage.tsx
import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Box, Button, CircularProgress, Typography } from '@mui/material'
import { ApiError } from '../../shared/api/client'
import {
  finishAttempt, getAttempt, revealAnswer, saveScores, startChapterAttempt, startExamAttempt,
  type FinalExamAttempt,
} from '../../shared/api/finalExamApi'
import { attemptProgress, canReveal, formatScore } from '../../shared/api/finalExamMappers'
import { tokens, radii } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { ExamTimer } from './components/ExamTimer'
import { QuestionCard } from './components/QuestionCard'

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.')

/** One page for both modes: a timed whole exam, or a chapter drill. */
export function FinalExamAttemptPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const [attempt, setAttempt] = useState<FinalExamAttempt | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let alive = true
    getAttempt(id).then((a) => alive && setAttempt(a)).catch((e) => alive && setError(message(e)))
    return () => { alive = false }
  }, [id])

  const run = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    try { await fn() } catch (e) { setError(message(e)) } finally { setBusy(false) }
  }, [])

  if (error && !attempt) return <Typography sx={{ p: '16px', color: tokens.error }}>{error}</Typography>
  if (!attempt) return <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 240 }}><CircularProgress /></Box>

  const progress = attemptProgress(attempt)
  const revealOpen = canReveal(attempt)
  const title = attempt.mode === 'exam'
    ? `${attempt.titleFa} — ${attempt.sessionLabel ?? ''}`
    : `${attempt.titleFa} — فصل ${toFa(attempt.chapter ?? 0)}`

  const reveal = (qid: string) => run(async () => {
    const answer = await revealAnswer(attempt.id, qid)
    setAttempt((a) => a && { ...a, questions: a.questions.map((q) => (q.id === qid ? { ...q, revealed: true, answer } : q)) })
  })
  const score = (qid: string, s: number) => run(async () => setAttempt(await saveScores(attempt.id, { [qid]: s })))
  const finish = () => run(async () => setAttempt(await finishAttempt(attempt.id)))
  const again = () => run(async () => {
    const next = attempt.mode === 'exam' && attempt.examId
      ? await startExamAttempt(attempt.examId)
      : await startChapterAttempt(attempt.subject, attempt.chapter ?? 1)
    nav(`/app/final-exams/attempts/${next.id}`, { replace: true })
  })

  return (
    <Box sx={{ px: '16px', pt: '12px' }}>
      <Box sx={{ position: 'sticky', top: 0, zIndex: 1, py: '10px', backgroundColor: tokens.bg, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
        <Box sx={{ minWidth: 0 }}>
          <Typography component="h1" sx={{ m: 0, fontSize: 15, fontWeight: 800, color: tokens.fg }}>{title}</Typography>
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>
            {toFa(progress.total)} سؤال · {toFa(progress.scored)} نمره داده شده
          </Typography>
        </Box>
        {attempt.mode === 'exam' && !attempt.finishedAt && attempt.durationMinutes && (
          <ExamTimer startedAt={attempt.startedAt} durationMinutes={attempt.durationMinutes} />
        )}
      </Box>

      {attempt.mode === 'exam' && !attempt.finishedAt && (
        <Typography sx={{ fontSize: 12.5, color: tokens.muted, mb: '12px' }}>
          جواب‌ها را روی کاغذ بنویس. وقتی تمام شد «پایان امتحان» را بزن تا پاسخ رسمی هر سؤال باز شود.
        </Typography>
      )}

      {attempt.gradedAt && (
        <Box sx={{ p: '14px', mb: '12px', borderRadius: `${radii.md}px`, backgroundColor: tokens.accentPale, textAlign: 'center' }}>
          <Typography sx={{ fontSize: 13, color: tokens.accentStrong }}>نمرهٔ تو</Typography>
          <Typography sx={{ fontSize: 28, fontWeight: 900, color: tokens.accentStrong }}>
            {toFa(formatScore(attempt.totalScore))} از {toFa(formatScore(attempt.maxTotal))}
          </Typography>
          <Button variant="contained" disabled={busy} onClick={again} sx={{ mt: '8px' }}>دوباره</Button>
        </Box>
      )}

      {error && <Typography sx={{ color: tokens.error, fontSize: 13, mb: '8px' }}>{error}</Typography>}

      {attempt.questions.map((q) => (
        <QuestionCard key={q.id} question={q} canReveal={revealOpen} busy={busy}
          onReveal={() => reveal(q.id)} onScore={(s) => score(q.id, s)} />
      ))}

      {attempt.mode === 'exam' && !attempt.finishedAt && (
        <Button fullWidth variant="contained" disabled={busy} onClick={finish} sx={{ my: '16px' }}>
          پایان امتحان
        </Button>
      )}
    </Box>
  )
}
```

- [ ] **Step 4: Catalog page**

```tsx
// front/curve/src/pages/FinalExams/FinalExamsPage.tsx
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'
import { ApiError } from '../../shared/api/client'
import {
  getFinalExamCatalog, startChapterAttempt, startExamAttempt,
  type CatalogSubject, type FinalExamAttempt, type FinalExamCatalog, type Track,
} from '../../shared/api/finalExamApi'
import { TRACK_LABELS, examBadge, formatScore } from '../../shared/api/finalExamMappers'
import { AppIcon } from '../../shared/icons/AppIcon'
import { tokens, radii } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { getFinalExamTrack, saveFinalExamTrack } from '../../utils/storage'

const TRACKS: (Track | null)[] = [null, 'riazi', 'tajrobi', 'ensani']

function errorText(e: unknown): string {
  if (e instanceof ApiError && e.code === 'FINAL_EXAM_DISABLED') return 'این بخش هنوز فعال نشده است.'
  return e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.'
}

const chip = (on: boolean) => ({
  flex: 'none', height: 34, px: '14px', borderRadius: '17px', fontFamily: 'inherit', fontSize: 13, fontWeight: 700,
  border: `1px solid ${on ? tokens.accent : tokens.border}`, backgroundColor: on ? tokens.accent : tokens.surface,
  color: on ? tokens.accentOn : tokens.fg, cursor: 'pointer',
})

export function FinalExamsPage() {
  const nav = useNavigate()
  const [track, setTrack] = useState<Track | null>(() => getFinalExamTrack())
  const [catalog, setCatalog] = useState<FinalExamCatalog | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [tabs, setTabs] = useState<Record<string, 'exams' | 'chapters'>>({})

  useEffect(() => {
    let alive = true
    setCatalog(null); setError(null)
    getFinalExamCatalog(track).then((c) => alive && setCatalog(c)).catch((e) => alive && setError(errorText(e)))
    return () => { alive = false }
  }, [track])

  const pickTrack = (t: Track | null) => { setTrack(t); saveFinalExamTrack(t) }

  const open = async (key: string, start: () => Promise<FinalExamAttempt>) => {
    setBusy(key); setError(null)
    try {
      const a = await start()
      nav(`/app/final-exams/attempts/${a.id}`)
    } catch (e) {
      // 402 already opened the upgrade sheet (client.ts); nothing to add here.
      if (!(e instanceof ApiError && e.status === 402)) setError(errorText(e))
    } finally { setBusy(null) }
  }

  return (
    <Box sx={{ px: '16px', pt: '16px' }}>
      <Typography component="h1" sx={{ m: 0, fontSize: 20, fontWeight: 900, color: tokens.fg }}>امتحان نهایی</Typography>
      <Typography sx={{ fontSize: 12.5, color: tokens.muted, mt: '4px', mb: '14px' }}>
        سؤال‌های واقعی امتحان‌های نهایی سال‌های قبل، با پاسخ رسمی و توضیح قدم‌به‌قدم
      </Typography>

      <Box role="radiogroup" aria-label="رشته" sx={{ display: 'flex', gap: '8px', overflowX: 'auto', mb: '16px' }}>
        {TRACKS.map((t) => (
          <Box key={t ?? 'all'} component="button" type="button" role="radio" aria-checked={track === t}
            onClick={() => pickTrack(t)} sx={chip(track === t)}>
            {t ? TRACK_LABELS[t] : 'همه'}
          </Box>
        ))}
      </Box>

      {error && <Typography sx={{ color: tokens.error, fontSize: 13, mb: '12px' }}>{error}</Typography>}
      {!catalog && !error && <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 200 }}><CircularProgress /></Box>}
      {catalog && catalog.subjects.length === 0 && (
        <Typography sx={{ color: tokens.muted, fontSize: 13 }}>هنوز امتحانی برای این رشته منتشر نشده است.</Typography>
      )}

      {catalog?.subjects.map((s: CatalogSubject) => {
        const tab = tabs[s.subject] ?? 'exams'
        return (
          <Box component="section" key={s.subject} sx={{ mb: '22px' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '10px' }}>
              <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, color: tokens.fg }}>{s.titleFa}</Typography>
              <Box sx={{ display: 'flex', gap: '6px' }}>
                {(['exams', 'chapters'] as const).map((t) => (
                  <Box key={t} component="button" type="button" aria-pressed={tab === t}
                    onClick={() => setTabs((x) => ({ ...x, [s.subject]: t }))} sx={{ ...chip(tab === t), height: 30, fontSize: 12 }}>
                    {t === 'exams' ? 'امتحان‌ها' : 'فصل‌ها'}
                  </Box>
                ))}
              </Box>
            </Box>

            {tab === 'exams' && s.exams.map((e) => {
              const badge = examBadge(e)
              return (
                <Box key={e.id} component="button" type="button" disabled={busy !== null}
                  onClick={() => open(e.id, () => startExamAttempt(e.id))}
                  sx={{
                    width: '100%', display: 'flex', alignItems: 'center', gap: '12px', p: '12px', mb: '8px',
                    textAlign: 'start', fontFamily: 'inherit', cursor: 'pointer',
                    backgroundColor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px`,
                  }}>
                  <Box sx={{ width: 36, height: 36, borderRadius: '10px', display: 'grid', placeItems: 'center', flex: 'none',
                    backgroundColor: badge === 'locked' ? tokens.surfaceSunk : tokens.accentPale,
                    color: badge === 'locked' ? tokens.muted : tokens.accent }}>
                    <AppIcon name={badge === 'locked' ? 'lock' : 'book'} sx={{ '& svg': { width: 18, height: 18 } }} />
                  </Box>
                  <Box sx={{ flex: 1, minWidth: 0 }}>
                    <Typography sx={{ fontSize: 14, fontWeight: 700, color: tokens.fg }}>{e.sessionLabel}</Typography>
                    <Typography sx={{ fontSize: 11.5, color: tokens.muted }}>
                      {toFa(e.questionCount)} سؤال · {toFa(e.durationMinutes)} دقیقه
                      {e.lastAttempt?.gradedAt ? ` · آخرین نمره ${toFa(formatScore(e.lastAttempt.totalScore))}` : ''}
                    </Typography>
                  </Box>
                  {badge === 'free' && <Typography sx={{ fontSize: 11, fontWeight: 800, color: tokens.accent }}>رایگان</Typography>}
                  {busy === e.id ? <CircularProgress size={16} /> : <AppIcon name="chevron" sx={{ color: tokens.accent, '& svg': { width: 14, height: 14 } }} />}
                </Box>
              )
            })}

            {tab === 'chapters' && (s.chapters.length === 0
              ? <Typography sx={{ color: tokens.muted, fontSize: 13 }}>فصل‌بندی این درس هنوز آماده نیست.</Typography>
              : s.chapters.map((c) => {
                const key = `${s.subject}:${c.chapter}`
                return (
                  <Box key={key} component="button" type="button" disabled={busy !== null}
                    onClick={() => open(key, () => startChapterAttempt(s.subject, c.chapter))}
                    sx={{
                      width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'space-between', p: '12px', mb: '8px',
                      fontFamily: 'inherit', cursor: 'pointer', backgroundColor: tokens.surface,
                      border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px`,
                    }}>
                    <Typography sx={{ fontSize: 14, fontWeight: 700, color: tokens.fg }}>فصل {toFa(c.chapter)}</Typography>
                    <Typography sx={{ fontSize: 12, color: tokens.muted }}>
                      {busy === key ? '…' : `${toFa(c.questionCount)} سؤال`}
                    </Typography>
                  </Box>
                )
              }))}
          </Box>
        )
      })}
    </Box>
  )
}
```

- [ ] **Step 5: Home card, routes, env flag**

```tsx
// front/curve/src/pages/Home/components/FinalExamCard.tsx
import type { KeyboardEvent } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, radii } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'

/** Doorway to /app/final-exams. Hidden until VITE_FINAL_EXAM_ENABLED is "true",
 * so a build pointed at a backend with the flag off never shows a dead card. */
export function FinalExamCard() {
  const nav = useNavigate()
  if (import.meta.env.VITE_FINAL_EXAM_ENABLED !== 'true') return null
  const go = () => nav('/app/final-exams')
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go() }
  }
  return (
    <Box role="button" tabIndex={0} onClick={go} onKeyDown={onKeyDown} className="ta-card ta-final-exam-card"
      sx={{
        display: 'flex', alignItems: 'center', gap: '12px', p: '12px', mb: '16px',
        backgroundColor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px`,
        cursor: 'pointer', outline: 'none', '&:focus-visible': { boxShadow: `inset 0 0 0 2px ${tokens.accent}` },
      }}>
      <Box sx={{ width: 40, height: 40, borderRadius: '12px', backgroundColor: tokens.accentPale, display: 'grid', placeItems: 'center', flex: 'none', color: tokens.accent }}>
        <AppIcon name="target" sx={{ '& svg': { width: 20, height: 20 } }} />
      </Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 13.5, fontWeight: 700, color: tokens.fg }}>امتحان نهایی</Typography>
        <Typography sx={{ fontSize: 11.5, color: tokens.muted, mt: '2px' }}>سؤال‌های واقعی سال‌های قبل با پاسخ رسمی</Typography>
      </Box>
      <Box sx={{ width: 20, height: 20, display: 'grid', placeItems: 'center', color: tokens.accent, flex: 'none' }}>
        <AppIcon name="chevron" sx={{ '& svg': { width: 14, height: 14 } }} />
      </Box>
    </Box>
  )
}
```

In `src/app/router.tsx`:

1. Next to the `DailyChallengePage` lazy import, add:

```tsx
const FinalExamsPage = lazy(() => import('../pages/FinalExams/FinalExamsPage').then((m) => ({ default: m.FinalExamsPage })))
const FinalExamAttemptPage = lazy(() => import('../pages/FinalExams/FinalExamAttemptPage').then((m) => ({ default: m.FinalExamAttemptPage })))
```

2. After the daily-challenge route block, add:

```tsx
      // Final exam bank: its own destination, like the daily challenge.
      {
        element: <AppLayout subtle pb="120px" />,
        children: [
          { path: '/app/final-exams', element: suspended(<FinalExamsPage />) },
          { path: '/app/final-exams/attempts/:id', element: suspended(<FinalExamAttemptPage />) },
        ],
      },
```

In `src/pages/Home/HomePage.tsx`, import `FinalExamCard` and render `<FinalExamCard />` immediately after `<DailyChallengeCard />`.

In `front/curve/.env.example`, add `VITE_FINAL_EXAM_ENABLED=false`. If `src/env.d.ts` (or `vite-env.d.ts`) declares `ImportMetaEnv` fields, add `readonly VITE_FINAL_EXAM_ENABLED?: string`.

If `AppIcon` has no `target` or `lock` icon at build time, use `book` instead. Do not add new icons in this task.

- [ ] **Step 6: Static checks**

Run: `cd front/curve && pnpm exec tsc -b && pnpm lint && pnpm test:api && pnpm test:rtl && pnpm test:theme`
Expected: all pass with no new warnings in the new files.

- [ ] **Step 7: Drive it in the browser**

1. Start the backend with `FINAL_EXAM_ENABLED=true`. Seed one free published exam with two questions; a figure is optional. A seed snippet is in Task 9 Step 2.
2. Run `VITE_FINAL_EXAM_ENABLED=true pnpm dev`, log in, and check that the home card shows.
3. Open the catalog. Switch the track chips, then reload and confirm the chip is remembered.
4. Open the exam. Check that the timer counts down from 2:00:00 and is not 3½ hours off.
5. Check that «نمایش جواب» is disabled until «پایان امتحان» is pressed.
6. Reveal both answers and confirm the KaTeX renders.
7. Score both questions and confirm the summary card appears.
8. Press «دوباره» and check that it opens a fresh attempt.
9. With a paid exam and the free plan, confirm the upgrade sheet opens.
10. At 375px width, confirm there is no horizontal scroll.

- [ ] **Step 8: Commit**

```bash
git add front/curve/src/pages/FinalExams front/curve/src/pages/Home/components/FinalExamCard.tsx front/curve/src/pages/Home/HomePage.tsx front/curve/src/app/router.tsx front/curve/.env.example
git add front/curve/src/env.d.ts 2>/dev/null || true
git commit -m "feat(final-exam): catalog and attempt pages, home card"
```

---

### Task 9: Pilot with real exams, spec sync, full verification

**Files:**
- Modify: `docs/superpowers/specs/2026-10-06-final-exam-bank-design.md` (record the decisions from Global Constraints)
- No product code. This task proves the pipeline on real official PDFs.

- [ ] **Step 1: Ingest شیمی ۳ خرداد ۱۴۰۳ (two-file format)**

Run from `web-pwa/`. It needs `CHAT_URL`/`CHAT_API_KEY` with vision access and the chemistry corpus present.

```bash
venv/bin/python -m backend.scripts.ingest_final_exam \
  --questions ai/books/final_exams/12/1403-khordad/chemistry-question.pdf \
  --key ai/books/final_exams/12/1403-khordad/chemistry-key.pdf \
  --subject chemistry --title "شیمی ۳" --tracks riazi,tajrobi \
  --session "خرداد ۱۴۰۳" --year 1403 --duration 120 --dry-run > /tmp/fe-1403.json
```

Expected: JSON on stdout. Then check:
- The questions are numbered consecutively, and their `max_score` values sum to 20.
- Question 1's answer has `book_pages` containing 4, 40, 55, 78, 121 (the guide cites them).
- Question 4's LaTeX is readable.

Note every warning. If a whole page fails, rerun once; transient gateway errors happen. If the same page fails twice, raise `--resolution` in `render_pdf` to 200 and retry. **Report the outcome; do not tune prompts silently.**

Then run the same command without `--dry-run` and record the printed exam id.

- [ ] **Step 2: Review and publish in the admin panel**

1. Open `/admin`. Under امتحان نهایی → امتحان‌ها, use the «پیش‌نمایش» row action on the draft.
2. Compare the preview side by side with the PDF.
3. Fix text, answers and explanations in سؤال‌ها, then select them all → «تأیید سؤال‌ها».
4. Set `is_free` on this exam (it is the free sample), then «انتشار».

If the panel is unavailable locally, publish from a shell with the same rules:

```bash
venv/bin/python - <<'EOF'
from backend.app.database import SessionLocal
from backend.app.models.final_exam import FinalExam
from backend.app.services.final_exam_publish import publish_exam
db = SessionLocal()
exam = db.query(FinalExam).filter_by(session_label="خرداد ۱۴۰۳", subject="chemistry", status="draft").one()
for q in exam.questions:
    q.review_status = "approved"      # only after reading every question against the PDF
exam.is_free = True
publish_exam(db, exam)
print(exam.id, exam.status)
EOF
```

- [ ] **Step 3: Take it as a learner**

Run Task 8 Step 7 against this real exam. A chapter drill must show the chemistry chapters the refs resolved to.

- [ ] **Step 4: Ingest one combined-format paper (دی ۱۴۰۲)**

```bash
venv/bin/python -m backend.scripts.ingest_final_exam \
  --combined ai/books/final_exams/12/1402-dey/chemistry-both.pdf \
  --subject chemistry --title "شیمی ۳" --tracks riazi,tajrobi \
  --session "دی ۱۴۰۲" --year 1402 --duration 120 --dry-run > /tmp/fe-1402-dey.json
```

Expected:
- Pages 1–4 read as `questions` and pages 5–7 as `key`.
- Every question has an answer.
- Warnings are listed.

If page-kind detection misfires, record which pages misfired. Do not add a `--key-from-page` flag in this plan.

- [ ] **Step 5: Write the decisions back into the spec**

In the spec, apply these edits:
- **مدل داده:** replace `track` with `tracks` (JSON list) and add `title_fa`.
- **Pipeline:** the CLI path becomes `backend/scripts/ingest_final_exam.py`.
- **پنل ادمین:** the new Tier is `CURRICULUM` (OWNER and CONTENT write it).
- **فرانت:** the entry point is a home card under the daily challenge, behind `VITE_FINAL_EXAM_ENABLED`, and figures are loaded as blobs with the token.
- Add one line on what the pilot showed: warnings seen, and the share of questions needing manual fixes.

```bash
git add -f docs/superpowers/specs/2026-10-06-final-exam-bank-design.md
git commit -m "docs(final-exam): sync spec with implementation decisions and pilot results"
```

- [ ] **Step 6: Full verification**

Run: `venv/bin/python -m pytest backend/tests -q`
Expected: every test passes except the pre-existing `test_no_admin_routes_exist_unclassified`. Paste the summary line in the hand-off.

Run: `cd front/curve && pnpm build`
Expected: the build succeeds.
