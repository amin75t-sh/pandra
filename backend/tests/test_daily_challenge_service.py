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
    assert weak_item["questionIndex"] == 0


def test_weak_topic_item_does_not_duplicate_a_recent_items_pair():
    """Regression: when the learner's uncorrected mistake is on the SAME node
    as one of their most-recently-completed lessons, the weak-topic item must
    not end up with the exact same (nodeId, questionIndex) as a recent item.

    Each candidate node has exactly ONE question, so index selection is
    forced (randrange(1) == 0 always) -- this makes the old bug deterministic
    rather than a ~50% coin flip, and isolates the fix from RNG luck."""
    db = _db()
    base = datetime(2026, 9, 10, 8, 0, 0)
    _node_with_quiz(db, "r1", "n2", n_questions=1)
    _node_with_quiz(db, "r1", "n3", n_questions=1)
    _node_with_quiz(db, "r1", "nw", n_questions=1)
    # nw is the MOST recently completed lesson (and also has the uncorrected
    # mistake), n3 second-most-recent, n2 oldest -- so nw and n3 are the top-2
    # "recent" candidates, exactly where the old bug collides with weak_topic.
    db.add_all([_lesson_event("u1", "n2", base),
               _lesson_event("u1", "n3", base + timedelta(hours=1)),
               _lesson_event("u1", "nw", base + timedelta(hours=2))])
    db.add(QuizAnswerAttempt(user_id="u1", roadmap_node_id="nw", question_index=0,
                             selected_index=1, is_correct=False, created_at=base))
    db.commit()

    svc = DailyChallengeService(db)
    challenge = svc.generate_for_user("u1", date(2026, 9, 11))
    assert challenge is not None
    items = challenge.items
    assert len(items) == 3
    pairs = {(i["nodeId"], i["questionIndex"]) for i in items}
    assert len(pairs) == 3, f"expected 3 distinct (nodeId, questionIndex) pairs, got {pairs}"
    sources = [i["source"] for i in items]
    assert sources.count("weak_topic") == 1
    assert sources.count("recent") == 2


def test_weak_topic_reserved_index_excluded_from_recent_pick_on_same_node():
    """Coverage for the `available_indices` filtered-subset branch: when the
    weak-topic node has >=2 questions, the recent fill may still legitimately
    pick that SAME node again, but only at a DIFFERENT questionIndex than the
    one already reserved by the weak-topic item.

    This is a supplementary coverage test, not a RED/GREEN regression pair --
    against the pre-fix code this scenario is only a ~50% coin flip (rng.choice
    vs rng.randrange happening to avoid the collision), so it doesn't reliably
    fail before the fix. The deterministic regression is
    test_weak_topic_item_does_not_duplicate_a_recent_items_pair above."""
    db = _db()
    base = datetime(2026, 9, 10, 8, 0, 0)
    _node_with_quiz(db, "r1", "nw", n_questions=2)
    _node_with_quiz(db, "r1", "n2", n_questions=1)
    # nw is the most recently completed lesson AND has the uncorrected mistake
    # at index 0; n2 is older.
    db.add_all([_lesson_event("u1", "n2", base),
               _lesson_event("u1", "nw", base + timedelta(hours=1))])
    db.add(QuizAnswerAttempt(user_id="u1", roadmap_node_id="nw", question_index=0,
                             selected_index=1, is_correct=False, created_at=base))
    db.commit()

    svc = DailyChallengeService(db)
    challenge = svc.generate_for_user("u1", date(2026, 9, 11))
    assert challenge is not None
    items = challenge.items
    pairs = {(i["nodeId"], i["questionIndex"]) for i in items}
    assert len(pairs) == 3
    weak_item = next(i for i in items if i["source"] == "weak_topic")
    assert (weak_item["nodeId"], weak_item["questionIndex"]) == ("nw", 0)
    recent_on_nw = next((i for i in items if i["source"] == "recent" and i["nodeId"] == "nw"),
                        None)
    assert recent_on_nw is not None
    assert recent_on_nw["questionIndex"] == 1        # the only non-reserved index on nw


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


def test_get_today_degrades_gracefully_when_question_index_out_of_range():
    """A challenge item can reference a questionIndex that no longer exists if
    the quiz was regenerated with fewer questions after the challenge was
    created. _challenge_payload must degrade that one item, not raise."""
    db = _db()
    _node_with_quiz(db, "r1", "n1", n_questions=1)   # quiz now only has 1 question
    db.commit()
    svc = DailyChallengeService(db)
    challenge = svc.repo.create(
        user_id="u1", challenge_date=svc.local_today(),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 5, "source": "recent"}])
    out = svc.get_today("u1")
    assert out["available"] is True
    item = out["items"][0]
    assert item["question"] == ""
    assert item["options"] == []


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
