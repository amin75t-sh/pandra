#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The win-back system needs a truthful "last learning" stamp. These tests pin
every entry point that must write it, and the one-off backfill."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth          # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.progress      # noqa: F401
import backend.app.models.account       # noqa: F401
import backend.app.models.roadmaps      # noqa: F401
import backend.app.models.tutor         # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.final_exam    # noqa: F401
from backend.app.models.auth import User
from backend.app.models.account import QuizResult
from backend.app.models.final_exam import FinalExamAttempt
from backend.app.models.progress import XpEvent
from backend.app.models.roadmaps import Roadmap, RoadmapItemQuiz, RoadmapNode
from backend.app.models.tutor import TutorSession
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.final_exam_service import FinalExamService
from backend.app.services.learning_reward_service import LearningRewardService
from backend.app.services.progress_service import ProgressService

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db():
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db):
    u = User(phone="+989190000101")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def progress_service(db):
    return ProgressService(ProgressRepository(db))


@pytest.fixture
def quiz_service(db, user):
    rm = Roadmap(user_id=user.id, user_request="مثلثات")
    db.add(rm)
    db.flush()
    node = RoadmapNode(id="node-1", roadmap_id=rm.id, node_key="node-1",
                       order=1, header="سینوس")
    db.add(node)
    db.add(RoadmapItemQuiz(roadmap_id=rm.id, roadmap_node_id=node.id,
                           questions=[{"correct_index": 0, "difficulty": "easy"}]))
    db.commit()
    return LearningRewardService(db), rm.id


@pytest.fixture
def exam_service(db):
    return FinalExamService(db)


@pytest.fixture
def attempt(db, user):
    row = FinalExamAttempt(user_id=user.id, mode="exam")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_award_stamps_last_learning(db, user, progress_service):
    assert user.last_learning_at is None
    progress_service.award(user.id, event_type="lesson_completed",
                           idempotency_key="k1", lesson_id="node-1")
    db.refresh(user)
    assert user.last_learning_at is not None


def test_record_activity_stamps_last_learning(db, user, progress_service):
    progress_service.record_activity(user.id)
    db.refresh(user)
    assert user.last_learning_at is not None


def test_wrong_quiz_answer_stamps_last_learning(db, user, quiz_service):
    service, roadmap_id = quiz_service
    service.submit_quiz_answer(user.id, roadmap_id, "node-1", 0, selected_index=99)
    db.refresh(user)
    assert user.last_learning_at is not None


def test_final_exam_finish_stamps_last_learning(db, user, attempt, exam_service):
    exam_service.finish(user.id, attempt.id)
    db.refresh(user)
    assert user.last_learning_at is not None


def test_backfill_takes_the_newest_signal(db, user):
    base = datetime(2026, 11, 1, 12, 0)
    db.add(XpEvent(user_id=user.id, event_type="lesson_completed", requested_xp=1,
                   awarded_xp=1, idempotency_key="x1", created_at=base))
    db.add(QuizResult(user_id=user.id, total_questions=5, correct_count=4,
                      score=80, created_at=base + timedelta(days=2)))
    db.add(TutorSession(user_id=user.id, subject="ریاضی",
                        updated_at=base + timedelta(days=5)))
    db.commit()

    from backend.scripts.backfill_last_learning import compute_last_learning

    assert compute_last_learning(db)[user.id] == base + timedelta(days=5)


def test_backfill_works_in_a_process_that_imports_only_its_own_models(tmp_path):
    """`python -m backend.scripts.backfill_last_learning` has no app boot to
    register every mapper for it; the script must import what its queries need."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp_path / 'bf.db'}"}
    code = (
        "from backend.scripts.backfill_last_learning import compute_last_learning\n"
        "from backend.app.database import Base, engine, SessionLocal\n"
        "Base.metadata.create_all(engine)\n"
        "print(compute_last_learning(SessionLocal()))\n"
    )
    run = subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "{}"
