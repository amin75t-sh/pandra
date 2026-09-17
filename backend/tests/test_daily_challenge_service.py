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
    from sqlalchemy import select
    # Only add roadmap if it doesn't already exist in the session
    existing_roadmap = db.execute(select(Roadmap).where(Roadmap.id == roadmap_id)).scalar_one_or_none()
    if existing_roadmap is None:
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
