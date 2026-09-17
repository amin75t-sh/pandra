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
from backend.app.models.progress import XpEvent, QuizAnswerAttempt
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.repositories.progress_repository import ProgressRepository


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


def test_recent_completed_lesson_node_ids_skips_duplicate_before_limit_reached():
    db = _db()
    base = datetime(2026, 9, 10, 12, 0, 0)
    db.add_all([
        _event("u1", "n1", base + timedelta(hours=4)),
        _event("u1", "n1", base + timedelta(hours=3)),   # duplicate of n1, more recent than n2
        _event("u1", "n2", base + timedelta(hours=2)),
    ])
    db.commit()
    repo = ProgressRepository(db)
    ids = repo.recent_completed_lesson_node_ids("u1", limit=2)
    assert ids == ["n1", "n2"]   # the duplicate n1 row must be skipped, not counted twice


def test_find_uncorrected_mistake_excludes_a_corrected_pair():
    db = _db()
    base = datetime(2026, 9, 10, 12, 0, 0)
    db.add_all([
        QuizAnswerAttempt(user_id="u1", roadmap_node_id="n1", question_index=0,
                          selected_index=1, is_correct=False, created_at=base),
        QuizAnswerAttempt(user_id="u1", roadmap_node_id="n1", question_index=0,
                          selected_index=0, is_correct=True,
                          created_at=base + timedelta(minutes=5)),
    ])
    db.commit()
    repo = ProgressRepository(db)
    assert repo.find_uncorrected_mistake("u1") is None
