#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DailyChallengeService: generation algorithm (2 recent-lesson questions + 1
weak-topic question, with fallback + skip-when-insufficient-data rules from
docs/superpowers/specs/2026-09-17-daily-challenge-design.md)."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth                 # noqa: F401
from backend.app.models.auth import User
from backend.app.models.roadmaps import Roadmap, RoadmapNode, RoadmapItemQuiz
from backend.app.models.progress import XpEvent, QuizAnswerAttempt
from backend.app.services.daily_challenge_service import DailyChallengeService
from backend.app.errors import APIError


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
