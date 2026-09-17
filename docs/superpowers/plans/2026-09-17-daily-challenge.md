# Daily Challenge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire up the reserved `daily_challenge_completed` XP event into a real, batch-generated 3-question daily challenge, with its own fully modular backend slice.

**Architecture:** A new `daily_challenge` module (model, repository, service, schema, routes) that only *consumes* the existing XP system (`ProgressService.award`, `ProgressRepository`) and roadmap system (`RoadmapRepository`) — none of their files change except two narrow, additive read methods. Generation is batch-only, triggered by an internal endpoint an external cron calls once a day; the two learner-facing endpoints only ever read what that batch already produced.

**Tech Stack:** FastAPI, SQLAlchemy (declarative models, `Base.metadata.create_all` — no Alembic in this repo), Pydantic schemas, pytest + `TestClient` + in-memory SQLite (matches `backend/tests/test_progress.py`).

**Spec:** `docs/superpowers/specs/2026-09-17-daily-challenge-design.md`

## Global Constraints

- Reward is the existing `xp_config.XP_VALUES["daily_challenge_completed"] = 40` — do not change that value.
- "Coin" is a display-only label on XP; no new currency, balance, or ledger is introduced in the backend.
- Exactly 3 questions per challenge: 2 `"recent"` (from the learner's most recently completed lesson nodes) + 1 `"weak_topic"` (their latest not-yet-corrected wrong answer). If there is no uncorrected wrong answer, the 3rd slot falls back to another `"recent"` question instead.
- If fewer than 3 questions can be assembled for a user that day, no `DailyChallenge` row is created for them (silent skip, not an error).
- The reward fires once all 3 positions have been answered, **regardless of correctness** — this is a completion reward, not an accuracy reward.
- Generation is **batch-only**: `GET /api/daily-challenge` never generates on the fly.
- `POST /internal/daily-challenge/generate` is protected by a shared secret (`X-Internal-Token` header checked against `settings.DAILY_CHALLENGE_INTERNAL_TOKEN`), not user auth. An unset token means the endpoint always rejects (fail closed).
- The two learner-facing routes 404 while `settings.XP_ENABLE_DAILY_CHALLENGE` is `False` (existing flag, currently off) — same pattern as `adaptive_learning`'s `require_adaptive_learning_enabled`.
- No frontend changes in this plan — backend only.

---

## Task 1: `DailyChallenge` model

**Files:**
- Create: `backend/app/models/daily_challenge.py`
- Test: `backend/tests/test_daily_challenge_repo.py`

**Interfaces:**
- Produces: `DailyChallenge` SQLAlchemy model — columns `id`, `user_id`, `challenge_date` (Date), `items` (JSON list), `answers` (JSON dict), `completed_at` (nullable datetime), `created_at`; `UniqueConstraint("user_id", "challenge_date")`.

- [ ] **Step 1: Write the failing test**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DailyChallenge model + repository round-trip tests on an in-memory sqlite DB."""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth            # noqa: F401  users (FK target)
from backend.app.models.daily_challenge import DailyChallenge


def _db() -> Session:
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return Session(eng)


def test_insert_and_read_daily_challenge():
    db = _db()
    row = DailyChallenge(
        user_id="u1", challenge_date=date(2026, 9, 17),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}],
        answers={})
    db.add(row)
    db.commit()
    db.refresh(row)
    assert row.id
    assert row.completed_at is None
    assert row.items[0]["source"] == "recent"


def test_duplicate_user_and_date_rejected():
    db = _db()
    db.add(DailyChallenge(user_id="u1", challenge_date=date(2026, 9, 17), items=[], answers={}))
    db.commit()
    db.add(DailyChallenge(user_id="u1", challenge_date=date(2026, 9, 17), items=[], answers={}))
    with pytest.raises(IntegrityError):
        db.commit()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest backend/tests/test_daily_challenge_repo.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'backend.app.models.daily_challenge'`

- [ ] **Step 3: Write the model**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy model for the Daily Challenge feature
(docs/superpowers/specs/2026-09-17-daily-challenge-design.md).

One row per (user, local calendar day). `items` is fixed at 3 entries, assembled
once at generation time; `answers` fills in as the learner submits each one. Kept
in its own module so the XP/Level system (backend/app/models/progress.py) never
has to change to support it.
"""
import uuid
from datetime import datetime, timezone, date
from typing import Optional
from sqlalchemy import String, Date, DateTime, JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DailyChallenge(Base):
    __tablename__ = "daily_challenges"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    challenge_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Each entry: {"roadmapId", "nodeId", "questionIndex", "source": "recent"|"weak_topic"}.
    # Never contains correct_index — that is looked up fresh from the quiz at
    # grading time, same rule the rest of the XP system follows.
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Keyed by position ("0"|"1"|"2") -> {"selectedIndex", "correct", "answeredAt"}.
    answers: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "challenge_date", name="uq_daily_challenges_user_date"),
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest backend/tests/test_daily_challenge_repo.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add backend/app/models/daily_challenge.py backend/tests/test_daily_challenge_repo.py
git commit -m "feat: add DailyChallenge model"
```

---

## Task 2: `DailyChallengeRepository`

**Files:**
- Create: `backend/app/repositories/daily_challenge_repository.py`
- Test: `backend/tests/test_daily_challenge_repo.py` (append)

**Interfaces:**
- Consumes: `DailyChallenge` (Task 1), `backend.app.models.auth.User`
- Produces: `DailyChallengeRepository(db: Session)` with:
  - `get_for_date(user_id: str, challenge_date: date) -> Optional[DailyChallenge]`
  - `get_owned(challenge_id: str, user_id: str) -> Optional[DailyChallenge]`
  - `create(*, user_id: str, challenge_date: date, items: list) -> DailyChallenge`
  - `list_active_user_ids() -> List[str]`
  - `commit() -> None`

- [ ] **Step 1: Write the failing test (append to `backend/tests/test_daily_challenge_repo.py`)**

```python
from backend.app.repositories.daily_challenge_repository import DailyChallengeRepository
from backend.app.models.auth import User


def test_create_then_get_for_date():
    db = _db()
    repo = DailyChallengeRepository(db)
    created = repo.create(
        user_id="u1", challenge_date=date(2026, 9, 17),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}])
    assert created.id
    got = repo.get_for_date("u1", date(2026, 9, 17))
    assert got is not None and got.id == created.id
    assert repo.get_for_date("u1", date(2026, 9, 18)) is None


def test_get_owned_rejects_other_user():
    db = _db()
    repo = DailyChallengeRepository(db)
    created = repo.create(user_id="owner", challenge_date=date(2026, 9, 17), items=[])
    assert repo.get_owned(created.id, "owner") is not None
    assert repo.get_owned(created.id, "someone-else") is None


def test_list_active_user_ids_excludes_inactive():
    db = _db()
    db.add(User(id="active1", phone="0900", is_active=True))
    db.add(User(id="inactive1", phone="0901", is_active=False))
    db.commit()
    repo = DailyChallengeRepository(db)
    ids = repo.list_active_user_ids()
    assert "active1" in ids
    assert "inactive1" not in ids
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest backend/tests/test_daily_challenge_repo.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'backend.app.repositories.daily_challenge_repository'`

- [ ] **Step 3: Write the repository**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for DailyChallenge rows. Pure persistence — the generation
algorithm and grading logic live in DailyChallengeService."""
from datetime import date
from typing import Optional, List
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.app.models.daily_challenge import DailyChallenge
from backend.app.models.auth import User


class DailyChallengeRepository:
    def __init__(self, db: Session):
        self.db = db

    def commit(self) -> None:
        self.db.commit()

    def get_for_date(self, user_id: str, challenge_date: date) -> Optional[DailyChallenge]:
        stmt = select(DailyChallenge).where(
            DailyChallenge.user_id == user_id,
            DailyChallenge.challenge_date == challenge_date)
        return self.db.execute(stmt).scalar_one_or_none()

    def get_owned(self, challenge_id: str, user_id: str) -> Optional[DailyChallenge]:
        stmt = select(DailyChallenge).where(
            DailyChallenge.id == challenge_id, DailyChallenge.user_id == user_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def create(self, *, user_id: str, challenge_date: date, items: list) -> DailyChallenge:
        row = DailyChallenge(user_id=user_id, challenge_date=challenge_date,
                             items=items, answers={})
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def list_active_user_ids(self) -> List[str]:
        stmt = select(User.id).where(User.is_active.is_(True))
        return [row[0] for row in self.db.execute(stmt).all()]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest backend/tests/test_daily_challenge_repo.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add backend/app/repositories/daily_challenge_repository.py backend/tests/test_daily_challenge_repo.py
git commit -m "feat: add DailyChallengeRepository"
```

---

## Task 3: `RoadmapRepository` node/quiz lookup by node id alone

**Files:**
- Modify: `backend/app/repositories/roadmap_repository.py`
- Test: Create `backend/tests/test_daily_challenge_selection.py`

**Interfaces:**
- Produces: `RoadmapRepository.get_node_by_id(node_id: str) -> Optional[RoadmapNode]`, `RoadmapRepository.get_quiz_by_node(node_id: str) -> Optional[RoadmapItemQuiz]`

Context: an `XpEvent` only stores `source_entity_id` (the node id), never the roadmap id, so the daily challenge generator (which reads recently-completed nodes from `xp_events`) needs a node-id-only lookup. The existing `get_node`/`get_quiz` both require `roadmap_id` up front.

- [ ] **Step 1: Write the failing test**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-side helpers the Daily Challenge generator needs from the roadmap and
progress repositories: node/quiz lookup by node id alone (an XpEvent only
carries the node id, not its roadmap id), the learner's most recently
completed-lesson nodes, and their latest not-yet-corrected wrong answer."""
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth              # noqa: F401
from backend.app.models.roadmaps import Roadmap, RoadmapNode, RoadmapItemQuiz
from backend.app.repositories.roadmap_repository import RoadmapRepository


def _db() -> Session:
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return Session(eng)


def _seed_node_with_quiz(db, *, roadmap_id="r1", node_id="n1"):
    db.add(Roadmap(id=roadmap_id, user_request="x", role="student"))
    db.add(RoadmapNode(id=node_id, roadmap_id=roadmap_id, node_key="k1", order=1, header="h"))
    db.add(RoadmapItemQuiz(roadmap_id=roadmap_id, roadmap_node_id=node_id,
                           questions=[{"question": "q", "options": ["a", "b"],
                                      "correct_index": 0}]))
    db.commit()


def test_get_node_by_id_found_and_missing():
    db = _db()
    _seed_node_with_quiz(db)
    repo = RoadmapRepository(db)
    node = repo.get_node_by_id("n1")
    assert node is not None and node.roadmap_id == "r1"
    assert repo.get_node_by_id("missing") is None


def test_get_quiz_by_node_found_and_missing():
    db = _db()
    _seed_node_with_quiz(db)
    repo = RoadmapRepository(db)
    quiz = repo.get_quiz_by_node("n1")
    assert quiz is not None and len(quiz.questions) == 1
    assert repo.get_quiz_by_node("missing") is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest backend/tests/test_daily_challenge_selection.py -v`
Expected: FAIL with `AttributeError: 'RoadmapRepository' object has no attribute 'get_node_by_id'`

- [ ] **Step 3: Add the two methods to `backend/app/repositories/roadmap_repository.py`**

Add immediately after `get_owned_node` (the method ending around line 333, right before `list_roadmaps`):

```python
    def get_node_by_id(self, node_id: str) -> Optional[RoadmapNode]:
        """Node lookup by id alone — for callers (e.g. the daily challenge
        generator) that only have the node id, not its roadmap id."""
        return self.db.get(RoadmapNode, node_id)
```

Add immediately after `get_quiz` (the method ending around line 388, right before `save_quiz`):

```python
    def get_quiz_by_node(self, node_id: str) -> Optional[RoadmapItemQuiz]:
        """Quiz lookup by node id alone, same rationale as get_node_by_id."""
        stmt = (select(RoadmapItemQuiz)
                .where(RoadmapItemQuiz.roadmap_node_id == node_id)
                .order_by(RoadmapItemQuiz.created_at.desc()))
        return self.db.scalars(stmt).first()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest backend/tests/test_daily_challenge_selection.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add backend/app/repositories/roadmap_repository.py backend/tests/test_daily_challenge_selection.py
git commit -m "feat: add node-id-only lookups to RoadmapRepository"
```

---

## Task 4: `ProgressRepository` selection helpers

**Files:**
- Modify: `backend/app/repositories/progress_repository.py`
- Test: `backend/tests/test_daily_challenge_selection.py` (append)

**Interfaces:**
- Produces: `ProgressRepository.recent_completed_lesson_node_ids(user_id: str, limit: int) -> List[str]`, `ProgressRepository.find_uncorrected_mistake(user_id: str) -> Optional[Tuple[str, int]]`

- [ ] **Step 1: Write the failing test (append to `backend/tests/test_daily_challenge_selection.py`)**

Add these imports near the top of the file (alongside the existing ones):

```python
from backend.app.models.progress import XpEvent, QuizAnswerAttempt
from backend.app.repositories.progress_repository import ProgressRepository
```

Append:

```python
def _event(user_id, node_id, created_at):
    return XpEvent(user_id=user_id, event_type="lesson_completed", requested_xp=30,
                   awarded_xp=30, source_entity_type="roadmap_node",
                   source_entity_id=node_id, idempotency_key=f"lesson:{node_id}:{created_at}",
                   created_at=created_at)


def test_recent_completed_lesson_node_ids_dedupes_and_orders():
    db = _db()
    base = datetime(2026, 9, 10, 12, 0, 0)
    db.add_all([
        _event("u1", "n1", base),
        _event("u1", "n2", base + timedelta(hours=1)),
        _event("u1", "n1", base + timedelta(hours=2)),   # n1 again, more recent
        _event("u1", "n3", base + timedelta(hours=3)),
    ])
    db.commit()
    repo = ProgressRepository(db)
    ids = repo.recent_completed_lesson_node_ids("u1", limit=2)
    assert ids == ["n3", "n1"]      # most recent first, deduped, n2 excluded by limit


def test_find_uncorrected_mistake_returns_latest_unresolved():
    db = _db()
    base = datetime(2026, 9, 10, 12, 0, 0)
    db.add_all([
        QuizAnswerAttempt(user_id="u1", roadmap_node_id="n1", question_index=0,
                          selected_index=1, is_correct=False, created_at=base),
        QuizAnswerAttempt(user_id="u1", roadmap_node_id="n1", question_index=0,
                          selected_index=0, is_correct=True,
                          created_at=base + timedelta(minutes=5)),
        QuizAnswerAttempt(user_id="u1", roadmap_node_id="n2", question_index=1,
                          selected_index=2, is_correct=False,
                          created_at=base + timedelta(minutes=10)),
    ])
    db.commit()
    repo = ProgressRepository(db)
    # n1/q0 was corrected afterwards, so the unresolved one is n2/q1.
    assert repo.find_uncorrected_mistake("u1") == ("n2", 1)


def test_find_uncorrected_mistake_none_when_clean():
    db = _db()
    repo = ProgressRepository(db)
    assert repo.find_uncorrected_mistake("u1") is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest backend/tests/test_daily_challenge_selection.py -v`
Expected: FAIL with `AttributeError: 'ProgressRepository' object has no attribute 'recent_completed_lesson_node_ids'`

- [ ] **Step 3: Add the two methods to `backend/app/repositories/progress_repository.py`**

Change the typing import at the top of the file:

```python
from typing import Optional, List, Tuple
```

Add the two methods after `add_quiz_attempt` (right before the `# ---- badges (optional) ----` comment):

```python
    # ---- daily challenge selection helpers -----------------------------------
    def recent_completed_lesson_node_ids(self, user_id: str, limit: int) -> List[str]:
        """Distinct roadmap node ids from this learner's most recent
        `lesson_completed` events, most recent first. Scans a generous window of
        raw events (not just `limit`) so dedup doesn't starve the result."""
        stmt = (select(XpEvent.source_entity_id)
                .where(XpEvent.user_id == user_id,
                       XpEvent.event_type == "lesson_completed")
                .order_by(XpEvent.created_at.desc())
                .limit(200))
        seen: List[str] = []
        for (node_id,) in self.db.execute(stmt):
            if node_id and node_id not in seen:
                seen.append(node_id)
            if len(seen) >= limit:
                break
        return seen

    def find_uncorrected_mistake(self, user_id: str) -> Optional[Tuple[str, int]]:
        """The most recent (node_id, question_index) whose LATEST attempt is
        still wrong — i.e. a mistake the learner hasn't corrected since. Returns
        None once every attempted question's latest attempt is correct."""
        stmt = (select(QuizAnswerAttempt)
                .where(QuizAnswerAttempt.user_id == user_id)
                .order_by(QuizAnswerAttempt.created_at.desc())
                .limit(200))
        seen = set()
        for att in self.db.execute(stmt).scalars():
            key = (att.roadmap_node_id, att.question_index)
            if key in seen:
                continue
            seen.add(key)
            if not att.is_correct:
                return key
        return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest backend/tests/test_daily_challenge_selection.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add backend/app/repositories/progress_repository.py backend/tests/test_daily_challenge_selection.py
git commit -m "feat: add daily-challenge selection helpers to ProgressRepository"
```

---

## Task 5: `DailyChallengeService` — generation algorithm

**Files:**
- Create: `backend/app/services/daily_challenge_service.py`
- Test: Create `backend/tests/test_daily_challenge_service.py`

**Interfaces:**
- Consumes: `DailyChallengeRepository` (Task 2), `RoadmapRepository.get_node_by_id`/`get_quiz_by_node` (Task 3), `ProgressRepository.recent_completed_lesson_node_ids`/`find_uncorrected_mistake` (Task 4), `ProgressService` (existing, unchanged).
- Produces: `DailyChallengeService(db: Session)` with:
  - `local_today() -> date`
  - `generate_for_user(user_id: str, target_date: date) -> Optional[DailyChallenge]`
  - `generate_for_all_users(target_date: date) -> Dict[str, Any]` — `{"challengeDate": str, "createdCount": int, "alreadyExistedCount": int, "skippedCount": int}`

- [ ] **Step 1: Write the failing test**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DailyChallengeService: generation algorithm (2 recent-lesson questions + 1
weak-topic question, with fallback + skip-when-insufficient-data rules from
docs/superpowers/specs/2026-09-17-daily-challenge-design.md)."""
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth                 # noqa: F401
from backend.app.models.auth import User
from backend.app.models.roadmaps import Roadmap, RoadmapNode, RoadmapItemQuiz
from backend.app.models.progress import XpEvent, QuizAnswerAttempt
from backend.app.services.daily_challenge_service import DailyChallengeService


def _db() -> Session:
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return Session(eng)


def _node_with_quiz(db, roadmap_id, node_id, n_questions=1):
    db.add(Roadmap(id=roadmap_id, user_request="x", role="student"))
    db.add(RoadmapNode(id=node_id, roadmap_id=roadmap_id, node_key=node_id, order=1, header="h"))
    db.add(RoadmapItemQuiz(roadmap_id=roadmap_id, roadmap_node_id=node_id,
                           questions=[{"question": f"q{i}", "options": ["a", "b"],
                                      "correct_index": 0} for i in range(n_questions)]))


def _lesson_event(user_id, node_id, created_at):
    return XpEvent(user_id=user_id, event_type="lesson_completed", requested_xp=30,
                   awarded_xp=30, source_entity_type="roadmap_node",
                   source_entity_id=node_id, idempotency_key=f"lesson:{node_id}:{created_at}",
                   created_at=created_at)


def test_generates_two_recent_plus_one_weak_topic():
    db = _db()
    base = datetime(2026, 9, 10, 8, 0, 0)
    _node_with_quiz(db, "r1", "n1")
    _node_with_quiz(db, "r1", "n2")
    _node_with_quiz(db, "r1", "n3")
    db.add_all([_lesson_event("u1", "n1", base),
               _lesson_event("u1", "n2", base + timedelta(hours=1))])
    db.add(QuizAnswerAttempt(user_id="u1", roadmap_node_id="n3", question_index=0,
                             selected_index=1, is_correct=False, created_at=base))
    db.commit()

    svc = DailyChallengeService(db)
    challenge = svc.generate_for_user("u1", date(2026, 9, 11))
    assert challenge is not None
    sources = [i["source"] for i in challenge.items]
    assert sources.count("recent") == 2
    assert sources.count("weak_topic") == 1
    weak_item = next(i for i in challenge.items if i["source"] == "weak_topic")
    assert weak_item["nodeId"] == "n3"


def test_falls_back_to_third_recent_when_no_wrong_answer():
    db = _db()
    base = datetime(2026, 9, 10, 8, 0, 0)
    for i, nid in enumerate(["n1", "n2", "n3"]):
        _node_with_quiz(db, "r1", nid)
        db.add(_lesson_event("u1", nid, base + timedelta(hours=i)))
    db.commit()

    svc = DailyChallengeService(db)
    challenge = svc.generate_for_user("u1", date(2026, 9, 11))
    assert challenge is not None
    assert all(i["source"] == "recent" for i in challenge.items)
    assert len({i["nodeId"] for i in challenge.items}) == 3


def test_skips_user_with_insufficient_data():
    db = _db()
    _node_with_quiz(db, "r1", "n1")
    db.add(_lesson_event("u1", "n1", datetime(2026, 9, 10, 8, 0, 0)))
    db.commit()          # only one usable node, no wrong answers -> can't reach 3

    svc = DailyChallengeService(db)
    assert svc.generate_for_user("u1", date(2026, 9, 11)) is None


def test_generate_for_user_is_idempotent_same_day():
    db = _db()
    for i, nid in enumerate(["n1", "n2", "n3"]):
        _node_with_quiz(db, "r1", nid)
        db.add(_lesson_event("u1", nid, datetime(2026, 9, 10, 8, i, 0)))
    db.commit()

    svc = DailyChallengeService(db)
    first = svc.generate_for_user("u1", date(2026, 9, 11))
    second = svc.generate_for_user("u1", date(2026, 9, 11))
    assert first.id == second.id


def test_generate_for_all_users_summarizes_created_and_skipped():
    db = _db()
    db.add(User(id="ready", phone="0900", is_active=True))
    db.add(User(id="empty", phone="0901", is_active=True))
    db.add(User(id="disabled", phone="0902", is_active=False))
    for i, nid in enumerate(["n1", "n2", "n3"]):
        _node_with_quiz(db, "r1", nid)
        db.add(_lesson_event("ready", nid, datetime(2026, 9, 10, 8, i, 0)))
    db.commit()

    svc = DailyChallengeService(db)
    summary = svc.generate_for_all_users(date(2026, 9, 11))
    assert summary["createdCount"] == 1          # only "ready"
    assert summary["skippedCount"] == 1           # "empty" had no data
    assert summary["challengeDate"] == "2026-09-11"

    # a second run the same day creates nothing new
    summary2 = svc.generate_for_all_users(date(2026, 9, 11))
    assert summary2["createdCount"] == 0
    assert summary2["alreadyExistedCount"] == 1
    assert summary2["skippedCount"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest backend/tests/test_daily_challenge_service.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'backend.app.services.daily_challenge_service'`

- [ ] **Step 3: Write the service (generation part)**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Daily Challenge generation, retrieval and grading (spec:
docs/superpowers/specs/2026-09-17-daily-challenge-design.md).

Kept fully separate from the XP/Level system's own files — this service only
CONSUMES ProgressService (for the reward) and ProgressRepository/RoadmapRepository
(for read access); it never modifies them.
"""
import random
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.daily_challenge import DailyChallenge
from backend.app.repositories.daily_challenge_repository import DailyChallengeRepository
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.services.progress_service import ProgressService

RECENT_COUNT = 2
TOTAL_QUESTIONS = 3
# Generous enough that "most recently completed lessons" rarely runs dry before
# a usable (quizzed) node is found, without scanning the whole ledger.
CANDIDATE_POOL_SIZE = 8


class DailyChallengeService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = DailyChallengeRepository(db)
        self.roadmaps = RoadmapRepository(db)
        self.progress_repo = ProgressRepository(db)
        self.progress_service = ProgressService(self.progress_repo)
        self.tz = ZoneInfo(settings.XP_TIMEZONE)

    def local_today(self) -> date:
        return datetime.now(timezone.utc).astimezone(self.tz).date()

    # ---- generation -----------------------------------------------------------
    def generate_for_user(self, user_id: str, target_date: date) -> Optional[DailyChallenge]:
        existing = self.repo.get_for_date(user_id, target_date)
        if existing is not None:
            return existing
        items = self._select_items(user_id, target_date)
        if len(items) < TOTAL_QUESTIONS:
            return None
        return self.repo.create(user_id=user_id, challenge_date=target_date, items=items)

    def generate_for_all_users(self, target_date: date) -> Dict[str, Any]:
        created = 0
        already_existed = 0
        skipped = 0
        for user_id in self.repo.list_active_user_ids():
            if self.repo.get_for_date(user_id, target_date) is not None:
                already_existed += 1
                continue
            result = self.generate_for_user(user_id, target_date)
            if result is not None:
                created += 1
            else:
                skipped += 1
        return {"challengeDate": target_date.isoformat(), "createdCount": created,
                "alreadyExistedCount": already_existed, "skippedCount": skipped}

    def _select_items(self, user_id: str, target_date: date) -> List[Dict[str, Any]]:
        rng = random.Random(f"{user_id}:{target_date.isoformat()}")
        candidate_node_ids = self.progress_repo.recent_completed_lesson_node_ids(
            user_id, limit=CANDIDATE_POOL_SIZE)

        items: List[Dict[str, Any]] = []

        def add_next_recent() -> bool:
            used_node_ids = {i["nodeId"] for i in items}
            for node_id in candidate_node_ids:
                if node_id in used_node_ids:
                    continue
                node = self.roadmaps.get_node_by_id(node_id)
                quiz = self.roadmaps.get_quiz_by_node(node_id)
                if node is None or quiz is None or not quiz.questions:
                    continue
                question_index = rng.randrange(len(quiz.questions))
                items.append({"roadmapId": node.roadmap_id, "nodeId": node_id,
                              "questionIndex": question_index, "source": "recent"})
                return True
            return False

        while len(items) < RECENT_COUNT and add_next_recent():
            pass

        weak = self.progress_repo.find_uncorrected_mistake(user_id)
        added_weak = False
        if weak is not None:
            node_id, question_index = weak
            node = self.roadmaps.get_node_by_id(node_id)
            quiz = self.roadmaps.get_quiz_by_node(node_id)
            if (node is not None and quiz is not None
                    and 0 <= question_index < len(quiz.questions)):
                items.append({"roadmapId": node.roadmap_id, "nodeId": node_id,
                              "questionIndex": question_index, "source": "weak_topic"})
                added_weak = True

        if not added_weak:
            while len(items) < TOTAL_QUESTIONS and add_next_recent():
                pass

        return items
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest backend/tests/test_daily_challenge_service.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/daily_challenge_service.py backend/tests/test_daily_challenge_service.py
git commit -m "feat: add DailyChallengeService generation algorithm"
```

---

## Task 6: `DailyChallengeService` — retrieval + grading, and schemas

**Files:**
- Modify: `backend/app/services/daily_challenge_service.py`
- Create: `backend/app/schemas/daily_challenge.py`
- Test: `backend/tests/test_daily_challenge_service.py` (append)

**Interfaces:**
- Consumes: `backend.app.errors.not_found`/`bad_request`, `backend.app.schemas.progress.XpEventResponse` (for the schema's `awards` field type).
- Produces:
  - `DailyChallengeService.get_today(user_id: str) -> Dict[str, Any]` — `{"available": bool, "id"?, "items"?, "completed"?}`
  - `DailyChallengeService.submit_answer(user_id: str, challenge_id: str, *, position: int, selected_index: int) -> Dict[str, Any]` — `{"position", "correct", "correctIndex", "explanation", "completed", "awards"}`
  - `DailyChallengeOut`, `DailyChallengeAnswerRequest`, `DailyChallengeAnswerResponse`, `DailyChallengeGenerateResponse` (Pydantic schemas, used by Task 7's routes)

- [ ] **Step 1: Write the failing test (append to `backend/tests/test_daily_challenge_service.py`)**

Add this import near the top of the file:

```python
import pytest
from backend.app.errors import APIError
```

Append:

```python
def test_get_today_reports_unavailable_when_not_generated():
    db = _db()
    svc = DailyChallengeService(db)
    assert svc.get_today("u1") == {"available": False}


def test_get_today_exposes_questions_without_correct_index():
    db = _db()
    _node_with_quiz(db, "r1", "n1", n_questions=1)
    db.commit()
    svc = DailyChallengeService(db)
    challenge = svc.repo.create(
        user_id="u1", challenge_date=svc.local_today(),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}])
    out = svc.get_today("u1")
    assert out["available"] is True
    assert out["completed"] is False
    item = out["items"][0]
    assert item["question"] == "q0"
    assert item["options"] == ["a", "b"]
    assert "correctIndex" not in item and "correct_index" not in item
    assert item["answered"] is False


def test_submit_answer_grades_and_records_attempt():
    db = _db()
    _node_with_quiz(db, "r1", "n1", n_questions=1)
    db.commit()
    svc = DailyChallengeService(db)
    challenge = svc.repo.create(
        user_id="u1", challenge_date=svc.local_today(),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}])
    result = svc.submit_answer("u1", challenge.id, position=0, selected_index=0)
    assert result["correct"] is True
    assert result["correctIndex"] == 0
    assert result["completed"] is True     # single-item challenge completes immediately
    assert len(result["awards"]) == 1
    assert result["awards"][0]["awardedXp"] == 40


def test_submit_answer_rewards_on_completion_even_if_wrong():
    db = _db()
    _node_with_quiz(db, "r1", "n1", n_questions=1)
    db.commit()
    svc = DailyChallengeService(db)
    challenge = svc.repo.create(
        user_id="u1", challenge_date=svc.local_today(),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}])
    result = svc.submit_answer("u1", challenge.id, position=0, selected_index=1)
    assert result["correct"] is False
    assert result["completed"] is True
    assert len(result["awards"]) == 1      # completion-based reward, not accuracy-based


def test_submit_answer_rejects_double_submission_of_same_position():
    db = _db()
    _node_with_quiz(db, "r1", "n1", n_questions=1)
    _node_with_quiz(db, "r1", "n2", n_questions=1)
    db.commit()
    svc = DailyChallengeService(db)
    challenge = svc.repo.create(
        user_id="u1", challenge_date=svc.local_today(),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"},
               {"roadmapId": "r1", "nodeId": "n2", "questionIndex": 0, "source": "recent"}])
    svc.submit_answer("u1", challenge.id, position=0, selected_index=0)
    with pytest.raises(APIError):
        svc.submit_answer("u1", challenge.id, position=0, selected_index=0)


def test_submit_answer_rejects_other_users_challenge():
    db = _db()
    _node_with_quiz(db, "r1", "n1", n_questions=1)
    db.commit()
    svc = DailyChallengeService(db)
    challenge = svc.repo.create(
        user_id="owner", challenge_date=svc.local_today(),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}])
    with pytest.raises(APIError):
        svc.submit_answer("intruder", challenge.id, position=0, selected_index=0)


def test_daily_cap_still_applies_to_challenge_reward():
    """The reward goes through ProgressService.award, so the existing 150/day
    cap (already covered by test_progress.py) automatically applies here too —
    this just confirms the call is wired through, not a re-test of the cap math."""
    db = _db()
    _node_with_quiz(db, "r1", "n1", n_questions=1)
    db.commit()
    svc = DailyChallengeService(db)
    for i in range(7):
        svc.progress_service.award("u1", event_type="exercise_correct_hard",
                                   idempotency_key=f"warmup{i}")
    # 140 XP spent (7 * 20 hard); 10 remain of the 150 daily cap
    challenge = svc.repo.create(
        user_id="u1", challenge_date=svc.local_today(),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}])
    result = svc.submit_answer("u1", challenge.id, position=0, selected_index=0)
    assert result["awards"][0]["awardedXp"] == 10     # capped, not the full 40
    assert result["awards"][0]["capApplied"] is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest backend/tests/test_daily_challenge_service.py -v`
Expected: FAIL with `AttributeError: 'DailyChallengeService' object has no attribute 'get_today'`

- [ ] **Step 3: Add retrieval + grading to the service**

Add these imports to `backend/app/services/daily_challenge_service.py` (alongside the existing ones):

```python
from backend.app.errors import not_found, bad_request
```

Append these methods to the `DailyChallengeService` class:

```python
    # ---- retrieval --------------------------------------------------------
    def get_today(self, user_id: str) -> Dict[str, Any]:
        challenge = self.repo.get_for_date(user_id, self.local_today())
        if challenge is None:
            return {"available": False}
        return self._challenge_payload(challenge)

    def _challenge_payload(self, challenge: DailyChallenge) -> Dict[str, Any]:
        items_out = []
        for position, item in enumerate(challenge.items):
            quiz = self.roadmaps.get_quiz_by_node(item["nodeId"])
            question = quiz.questions[item["questionIndex"]] if quiz else {}
            answer = (challenge.answers or {}).get(str(position))
            items_out.append({
                "position": position,
                "question": question.get("question", ""),
                "options": question.get("options", []),
                "source": item["source"],
                "answered": answer is not None,
                "selectedIndex": answer["selectedIndex"] if answer else None,
                "correct": answer["correct"] if answer else None,
            })
        return {"available": True, "id": challenge.id, "items": items_out,
                "completed": challenge.completed_at is not None}

    # ---- grading ------------------------------------------------------------
    def submit_answer(self, user_id: str, challenge_id: str, *, position: int,
                      selected_index: int) -> Dict[str, Any]:
        challenge = self.repo.get_owned(challenge_id, user_id)
        if challenge is None:
            raise not_found("DAILY_CHALLENGE_NOT_FOUND", "چالش روزانه پیدا نشد.")
        if not (0 <= position < len(challenge.items)):
            raise bad_request("موقعیت سؤال نامعتبر است.", {"code": "INVALID_POSITION"})
        answers = dict(challenge.answers or {})
        if str(position) in answers:
            raise bad_request("به این سؤال قبلاً پاسخ داده شده است.",
                              {"code": "POSITION_ALREADY_ANSWERED"})

        item = challenge.items[position]
        quiz = self.roadmaps.get_quiz_by_node(item["nodeId"])
        if quiz is None or not (0 <= item["questionIndex"] < len(quiz.questions)):
            raise not_found("QUIZ_NOT_FOUND", "کوییز مربوط به این سؤال پیدا نشد.")
        question = quiz.questions[item["questionIndex"]]
        correct_index = int(question.get("correct_index", 0))
        correct = selected_index == correct_index

        self.progress_repo.add_quiz_attempt(
            user_id=user_id, node_id=item["nodeId"], question_index=item["questionIndex"],
            selected_index=selected_index, is_correct=correct)

        answers[str(position)] = {"selectedIndex": selected_index, "correct": correct,
                                  "answeredAt": datetime.now(timezone.utc).isoformat()}
        challenge.answers = answers

        awards = []
        just_completed = len(answers) == len(challenge.items) and challenge.completed_at is None
        if just_completed:
            challenge.completed_at = datetime.now(timezone.utc)
            award = self.progress_service.award(
                user_id, event_type="daily_challenge_completed",
                idempotency_key=f"daily_challenge:{challenge.id}:completed",
                source_entity_type="daily_challenge", source_entity_id=challenge.id)
            awards.append(award)

        self.repo.commit()
        return {"position": position, "correct": correct, "correctIndex": correct_index,
                "explanation": question.get("explanation"),
                "completed": challenge.completed_at is not None, "awards": awards}
```

- [ ] **Step 4: Create the schemas**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for the Daily Challenge API. Mirrors the camelCase
convention + server-authoritative-correctness rule from schemas/progress.py:
a question's correct_index is never exposed until it has been answered."""
from typing import Optional, List
from pydantic import BaseModel, Field

from backend.app.schemas.progress import XpEventResponse


class DailyChallengeItemOut(BaseModel):
    position: int
    question: str
    options: List[str]
    source: str
    answered: bool
    selectedIndex: Optional[int] = None
    correct: Optional[bool] = None


class DailyChallengeOut(BaseModel):
    available: bool
    id: Optional[str] = None
    items: List[DailyChallengeItemOut] = Field(default_factory=list)
    completed: bool = False


class DailyChallengeAnswerRequest(BaseModel):
    position: int = Field(..., ge=0)
    selectedIndex: int = Field(..., ge=0)


class DailyChallengeAnswerResponse(BaseModel):
    position: int
    correct: bool
    correctIndex: int
    explanation: Optional[str] = None
    completed: bool
    awards: List[XpEventResponse] = Field(default_factory=list)


class DailyChallengeGenerateResponse(BaseModel):
    challengeDate: str
    createdCount: int
    alreadyExistedCount: int
    skippedCount: int
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest backend/tests/test_daily_challenge_service.py -v`
Expected: PASS (11 tests total)

- [ ] **Step 6: Commit**

```bash
git add backend/app/services/daily_challenge_service.py backend/app/schemas/daily_challenge.py \
       backend/tests/test_daily_challenge_service.py
git commit -m "feat: add DailyChallengeService retrieval/grading + schemas"
```

---

## Task 7: Routes, feature flag, internal-token auth, and registration

**Files:**
- Create: `backend/app/api/routes/daily_challenge.py`
- Modify: `backend/app/config.py`
- Modify: `backend/app/main.py`
- Test: Create `backend/tests/test_daily_challenge_api.py`

**Interfaces:**
- Consumes: `DailyChallengeService` (Tasks 5–6), `backend.app.api.routes.auth.get_current_user`, `backend.app.errors.forbidden`/`not_found`.
- Produces: `GET /api/daily-challenge`, `POST /api/daily-challenge/{challenge_id}/answers`, `POST /internal/daily-challenge/generate`; `settings.DAILY_CHALLENGE_INTERNAL_TOKEN`.

- [ ] **Step 1: Write the failing test**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API-level tests for the Daily Challenge feature: feature flag gating,
generation via the internal endpoint (+ its token auth), fetching today's
challenge, and answering through to the reward."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
from backend.app.config import settings
import backend.app.models.auth              # noqa: F401
import backend.app.models.progress          # noqa: F401
import backend.app.models.daily_challenge   # noqa: F401
from backend.app.models.roadmaps import Roadmap, RoadmapNode, RoadmapItemQuiz
from backend.app.models.progress import XpEvent

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    original_flag = settings.XP_ENABLE_DAILY_CHALLENGE
    original_token = settings.DAILY_CHALLENGE_INTERNAL_TOKEN
    settings.XP_ENABLE_DAILY_CHALLENGE = True
    settings.DAILY_CHALLENGE_INTERNAL_TOKEN = "test-secret"
    yield
    settings.XP_ENABLE_DAILY_CHALLENGE = original_flag
    settings.DAILY_CHALLENGE_INTERNAL_TOKEN = original_token


def _login(phone="09123456789") -> str:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]


def _auth(t):
    return {"Authorization": f"Bearer {t}"}


def _seed_three_question_setup(user_id: str):
    """3 distinct quizzed nodes + 2 lesson_completed events for the first two —
    enough for the generator to build a full recent-only challenge."""
    db = _TestSession()
    try:
        db.add(Roadmap(id="r1", user_id=user_id, user_request="x", role="student"))
        base = datetime(2026, 9, 10, 8, 0, 0)
        for i, nid in enumerate(["n1", "n2", "n3"]):
            db.add(RoadmapNode(id=nid, roadmap_id="r1", node_key=nid, order=i, header="h"))
            db.add(RoadmapItemQuiz(roadmap_id="r1", roadmap_node_id=nid,
                                   questions=[{"question": f"q-{nid}", "options": ["a", "b"],
                                              "correct_index": 0}]))
        for i, nid in enumerate(["n1", "n2"]):
            db.add(XpEvent(user_id=user_id, event_type="lesson_completed", requested_xp=30,
                           awarded_xp=30, source_entity_type="roadmap_node",
                           source_entity_id=nid, idempotency_key=f"lesson:{nid}",
                           created_at=base + timedelta(hours=i)))
        db.commit()
    finally:
        db.close()


def _generate(headers=None):
    h = {"X-Internal-Token": "test-secret"}
    if headers:
        h.update(headers)
    return client.post("/internal/daily-challenge/generate", headers=h)


# ---- feature flag gate ------------------------------------------------------
def test_get_daily_challenge_404s_when_feature_disabled():
    settings.XP_ENABLE_DAILY_CHALLENGE = False
    h = _auth(_login())
    r = client.get("/api/daily-challenge", headers=h)
    assert r.status_code == 404


def test_generate_is_a_noop_when_feature_disabled():
    settings.XP_ENABLE_DAILY_CHALLENGE = False
    _login()  # ensure a user exists
    r = _generate()
    assert r.status_code == 200
    assert r.json()["createdCount"] == 0


# ---- internal endpoint auth -------------------------------------------------
def test_internal_generate_rejects_missing_or_wrong_token():
    assert _generate(headers={"X-Internal-Token": "wrong"}).status_code == 403
    assert client.post("/internal/daily-challenge/generate").status_code == 403


def test_internal_generate_rejects_when_no_token_configured():
    settings.DAILY_CHALLENGE_INTERNAL_TOKEN = ""
    assert _generate().status_code == 403


# ---- happy path: generate -> get -> answer -> reward ------------------------
def test_full_flow_generate_fetch_answer_and_reward():
    token = _login()
    h = _auth(token)
    me = client.get("/api/auth/me", headers=h).json()
    _seed_three_question_setup(me["id"])

    gen = _generate()
    assert gen.status_code == 200
    assert gen.json()["createdCount"] == 1

    today = client.get("/api/daily-challenge", headers=h)
    assert today.status_code == 200
    body = today.json()
    assert body["available"] is True
    assert len(body["items"]) == 3
    challenge_id = body["id"]

    last = None
    for item in body["items"]:
        last = client.post(f"/api/daily-challenge/{challenge_id}/answers",
                           json={"position": item["position"], "selectedIndex": 0},
                           headers=h)
        assert last.status_code == 200

    assert last.json()["completed"] is True
    assert len(last.json()["awards"]) == 1
    assert last.json()["awards"][0]["awardedXp"] == 40

    progress = client.get("/api/progress", headers=h).json()
    assert progress["totalXp"] == 40

    # answering an already-completed challenge's position again is rejected
    again = client.post(f"/api/daily-challenge/{challenge_id}/answers",
                        json={"position": 0, "selectedIndex": 0}, headers=h)
    assert again.status_code == 400


def test_get_daily_challenge_unavailable_before_generation():
    h = _auth(_login())
    r = client.get("/api/daily-challenge", headers=h)
    assert r.status_code == 200
    assert r.json() == {"available": False, "id": None, "items": [], "completed": False}


def test_answering_someone_elses_challenge_404s():
    token_a = _login("09120000001")
    me_a = client.get("/api/auth/me", headers=_auth(token_a)).json()
    _seed_three_question_setup(me_a["id"])
    _generate()
    challenge_id = client.get("/api/daily-challenge", headers=_auth(token_a)).json()["id"]

    token_b = _login("09120000002")
    r = client.post(f"/api/daily-challenge/{challenge_id}/answers",
                    json={"position": 0, "selectedIndex": 0}, headers=_auth(token_b))
    assert r.status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest backend/tests/test_daily_challenge_api.py -v`
Expected: FAIL — `settings.DAILY_CHALLENGE_INTERNAL_TOKEN` doesn't exist yet (`AttributeError`), and the routes don't exist.

- [ ] **Step 3: Add the setting to `backend/app/config.py`**

In the `# ---- Level & XP system` block, right after the existing `XP_ENABLE_DAILY_CHALLENGE: bool = False` line, add:

```python
    # shared secret the nightly cron must send as `X-Internal-Token` to
    # POST /internal/daily-challenge/generate; empty means the endpoint always
    # rejects (fail closed, not open, on an unconfigured deployment)
    DAILY_CHALLENGE_INTERNAL_TOKEN: str = ""
```

- [ ] **Step 4: Create the routes**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI routes for the Daily Challenge feature (spec:
docs/superpowers/specs/2026-09-17-daily-challenge-design.md).

Two audiences: the learner-facing pair (auth required, gated behind
XP_ENABLE_DAILY_CHALLENGE) and one internal batch endpoint an external cron
calls once a day to generate that day's challenges for every active user —
protected by a shared secret, not user auth."""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import forbidden, not_found
from backend.app.api.routes.auth import get_current_user
from backend.app.services.daily_challenge_service import DailyChallengeService
from backend.app.schemas.daily_challenge import (
    DailyChallengeOut, DailyChallengeAnswerRequest, DailyChallengeAnswerResponse,
    DailyChallengeGenerateResponse)

log = logging.getLogger("daily_challenge")


def require_daily_challenge_enabled() -> None:
    """Same kill-switch pattern as adaptive_learning's gate: a disabled feature
    is indistinguishable from a not-yet-built one."""
    if not settings.XP_ENABLE_DAILY_CHALLENGE:
        raise not_found("DAILY_CHALLENGE_DISABLED", "This feature is not enabled.")


router = APIRouter(
    prefix="/api/daily-challenge", tags=["daily-challenge"],
    dependencies=[Depends(get_current_user), Depends(require_daily_challenge_enabled)])


@router.get("", response_model=DailyChallengeOut)
def get_today_challenge(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return DailyChallengeService(db).get_today(user.id)


@router.post("/{challenge_id}/answers", response_model=DailyChallengeAnswerResponse)
def answer_daily_challenge(challenge_id: str, req: DailyChallengeAnswerRequest,
                           db: Session = Depends(get_db), user=Depends(get_current_user)):
    return DailyChallengeService(db).submit_answer(
        user.id, challenge_id, position=req.position, selected_index=req.selectedIndex)


# ---- internal batch generation (external cron -> this endpoint) ------------
def require_internal_token(
        x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token")) -> None:
    """No user auth here — the caller is a cron job, not a learner. An unset
    DAILY_CHALLENGE_INTERNAL_TOKEN means the endpoint always rejects, so an
    unconfigured deployment fails closed rather than open."""
    if (not settings.DAILY_CHALLENGE_INTERNAL_TOKEN
            or x_internal_token != settings.DAILY_CHALLENGE_INTERNAL_TOKEN):
        raise forbidden("INVALID_INTERNAL_TOKEN", "Invalid or missing internal token.")


internal_router = APIRouter(
    prefix="/internal/daily-challenge", tags=["daily-challenge-internal"],
    include_in_schema=False, dependencies=[Depends(require_internal_token)])


@internal_router.post("/generate", response_model=DailyChallengeGenerateResponse)
def generate_daily_challenges(db: Session = Depends(get_db)):
    svc = DailyChallengeService(db)
    if not settings.XP_ENABLE_DAILY_CHALLENGE:
        return {"challengeDate": svc.local_today().isoformat(), "createdCount": 0,
                "alreadyExistedCount": 0, "skippedCount": 0}
    summary = svc.generate_for_all_users(svc.local_today())
    log.info("daily_challenge_generate date=%s created=%s existed=%s skipped=%s",
             summary["challengeDate"], summary["createdCount"],
             summary["alreadyExistedCount"], summary["skippedCount"])
    return summary
```

- [ ] **Step 5: Register the routers in `backend/app/main.py`**

Change:

```python
from backend.app.api.routes import roadmaps, auth, tutor, progress, account, adaptive_learning, catalog
```

to:

```python
from backend.app.api.routes import (
    roadmaps, auth, tutor, progress, account, adaptive_learning, catalog, daily_challenge)
```

Add after `app.include_router(catalog.router)`:

```python
app.include_router(daily_challenge.router)
app.include_router(daily_challenge.internal_router)
```

- [ ] **Step 6: Run the new test file to verify it passes**

Run: `pytest backend/tests/test_daily_challenge_api.py -v`
Expected: PASS (7 tests)

- [ ] **Step 7: Run the full backend suite to check for regressions**

Run: `pytest backend/tests -q`
Expected: PASS, no failures in previously-existing tests (in particular `test_progress.py`, `test_quiz_repo.py`, `test_quiz_service.py`, `test_roadmap_lesson_service.py`).

- [ ] **Step 8: Commit**

```bash
git add backend/app/api/routes/daily_challenge.py backend/app/config.py backend/app/main.py \
       backend/tests/test_daily_challenge_api.py
git commit -m "feat: add daily challenge API routes and wire up the feature flag"
```

---

## Follow-ups explicitly out of scope for this plan

- **Cron wiring**: `POST /internal/daily-challenge/generate` exists and is tested, but nothing yet calls it on a schedule. Ops needs to add a crontab entry (or equivalent) that POSTs to it once a day with the `X-Internal-Token` header set to `DAILY_CHALLENGE_INTERNAL_TOKEN`'s deployed value, and set `XP_ENABLE_DAILY_CHALLENGE=true` in that environment.
- **Frontend**: no UI consumes these endpoints yet.
