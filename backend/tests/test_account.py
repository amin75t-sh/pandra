#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the profile surfaces: /api/app settings, focus, notifications,
achievements, quiz results and the profile aggregate.

These endpoints replaced the frontend's mock data, so the things worth pinning
are the ones a mock could never get wrong: user scoping, server-derived values
(score, accuracy, badge unlocks), and the focus timer's state machine.
No network — nothing here touches the AI/RAG boundary.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth      # noqa: F401  users / otp / tokens
import backend.app.models.progress  # noqa: F401  user_progress / xp_events / badges
import backend.app.models.account   # noqa: F401  settings / focus / quiz results
from backend.app.models.notification import Notification
from backend.app import xp_config
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.progress_service import ProgressService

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
    # Other test modules register their own get_db override on the shared `app` at
    # import time and the last import wins, so re-assert ours for every test.
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _login(phone="09123456789") -> str:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]


def _award_lesson(headers):
    """Server-side XP award (the client-facing xp-events route no longer exists)."""
    uid = client.get("/api/auth/me", headers=headers).json()["id"]
    db = _TestSession()
    try:
        ProgressService(ProgressRepository(db)).award(
            uid, event_type="lesson_completed", idempotency_key="l:1")
    finally:
        db.close()


def _auth(t):
    return {"Authorization": f"Bearer {t}"}


def _user_id(headers) -> str:
    return client.get("/api/auth/me", headers=headers).json()["id"]


# ---- auth -------------------------------------------------------------------
@pytest.mark.parametrize("method,path", [
    ("get", "/api/app/settings"),
    ("patch", "/api/app/settings"),
    ("get", "/api/app/profile"),
    ("get", "/api/app/achievements"),
    ("get", "/api/app/notifications"),
    ("get", "/api/app/focus/sessions"),
    ("get", "/api/app/focus/summary"),
    ("get", "/api/app/quiz-results"),
])
def test_every_endpoint_requires_auth(method, path):
    kwargs = {"json": {}} if method == "patch" else {}
    r = getattr(client, method)(path, **kwargs)
    assert r.status_code == 401


# ---- settings ---------------------------------------------------------------
def test_settings_default_then_partial_update():
    h = _auth(_login())
    body = client.get("/api/app/settings", headers=h).json()
    assert body == {"dailyGoalMinutes": 60, "smartReminders": True,
                    "language": "fa", "shareProgress": False,
                    "avatarId": "pansa-default"}

    # PATCH touches only what it sends
    r = client.patch("/api/app/settings", json={"dailyGoalMinutes": 90}, headers=h)
    assert r.status_code == 200
    assert r.json()["dailyGoalMinutes"] == 90
    assert r.json()["smartReminders"] is True     # untouched

    # and it persists
    assert client.get("/api/app/settings", headers=h).json()["dailyGoalMinutes"] == 90


def test_settings_rejects_out_of_range_goal():
    h = _auth(_login())
    assert client.patch("/api/app/settings", json={"dailyGoalMinutes": 4},
                        headers=h).status_code == 400
    assert client.patch("/api/app/settings", json={"language": "de"},
                        headers=h).status_code == 400


def test_settings_are_per_user():
    a = _auth(_login("09120000001"))
    b = _auth(_login("09120000002"))
    client.patch("/api/app/settings", json={"dailyGoalMinutes": 120}, headers=a)
    assert client.get("/api/app/settings", headers=b).json()["dailyGoalMinutes"] == 60


# ---- focus sessions ---------------------------------------------------------
def _start_focus(h, planned=1500):
    return client.post("/api/app/focus/sessions",
                       json={"topic": "ریاضی — تابع", "goal": "حل ۱۰ تست",
                             "plannedSeconds": planned}, headers=h).json()


def _backdate(session_id, seconds):
    """Pretend the session started `seconds` ago (started_at is naive UTC)."""
    from backend.app.models.account import FocusSession
    d = _TestSession()
    try:
        row = d.get(FocusSession, session_id)
        row.started_at = (datetime.now(timezone.utc).replace(tzinfo=None)
                          - timedelta(seconds=seconds))
        d.commit()
    finally:
        d.close()


def _complete_focus(h, s, elapsed=None):
    return client.patch(f"/api/app/focus/sessions/{s['id']}",
                        json={"status": "completed",
                              "elapsedSeconds": elapsed or s["plannedSeconds"]},
                        headers=h)


def test_focus_completed_too_early_earns_no_xp():
    h = _auth(_login()); s = _start_focus(h, planned=1500)
    r = _complete_focus(h, s)
    assert r.json()["status"] == "completed"
    assert r.json()["awards"] == []
    assert client.get("/api/progress", headers=h).json()["totalXp"] == 0


def test_focus_completed_after_real_time_earns_xp():
    h = _auth(_login()); s = _start_focus(h, planned=1500)
    _backdate(s["id"], seconds=1500 - 30)
    r = _complete_focus(h, s)
    assert r.json()["awards"][0]["awardedXp"] == xp_config.XP_VALUES["focus_session_completed"]


def test_focus_under_ten_minutes_never_earns_xp():
    h = _auth(_login()); s = _start_focus(h, planned=540)
    _backdate(s["id"], seconds=600)
    assert _complete_focus(h, s).json()["awards"] == []


def test_starting_a_session_abandons_the_running_one():
    h = _auth(_login())
    a = _start_focus(h); b = _start_focus(h)
    sessions = client.get("/api/app/focus/sessions", headers=h).json()["sessions"]
    assert {x["id"]: x["status"] for x in sessions} == {a["id"]: "abandoned", b["id"]: "running"}
    assert client.get("/api/progress", headers=h).json()["totalXp"] == 0


def test_focus_session_completes_and_awards_xp_once():
    h = _auth(_login())
    s = _start_focus(h)
    _backdate(s["id"], seconds=1500)
    assert s["status"] == "running" and s["elapsedSeconds"] == 0

    r = client.patch(f"/api/app/focus/sessions/{s['id']}",
                     json={"status": "completed", "elapsedSeconds": 1500}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert body["endedAt"] is not None
    assert body["awards"][0]["awardedXp"] == xp_config.XP_VALUES["focus_session_completed"]

    # a finished session is immutable — a replayed completion cannot pay again
    again = client.patch(f"/api/app/focus/sessions/{s['id']}",
                         json={"status": "completed", "elapsedSeconds": 1500}, headers=h)
    assert again.status_code == 400
    assert again.json()["error"]["details"]["code"] == "FOCUS_SESSION_FINISHED"
    assert client.get("/api/progress", headers=h).json()["totalXp"] == 25


def test_focus_elapsed_is_clamped_to_planned():
    h = _auth(_login())
    s = _start_focus(h, planned=600)
    r = client.patch(f"/api/app/focus/sessions/{s['id']}",
                     json={"elapsedSeconds": 999_999}, headers=h)
    assert r.json()["elapsedSeconds"] == 600


def test_focus_summary_counts_only_completed_sessions():
    h = _auth(_login())
    done = _start_focus(h, planned=600)
    client.patch(f"/api/app/focus/sessions/{done['id']}",
                 json={"status": "completed", "elapsedSeconds": 600}, headers=h)
    quit_ = _start_focus(h, planned=600)
    client.patch(f"/api/app/focus/sessions/{quit_['id']}",
                 json={"status": "abandoned", "elapsedSeconds": 300}, headers=h)

    summary = client.get("/api/app/focus/summary", headers=h).json()
    assert summary["totalSeconds"] == 600        # the abandoned 300s is excluded
    assert summary["completedSessions"] == 1


def test_focus_session_of_another_user_is_not_found():
    a = _auth(_login("09120000001"))
    b = _auth(_login("09120000002"))
    s = _start_focus(a)
    r = client.patch(f"/api/app/focus/sessions/{s['id']}",
                     json={"status": "completed"}, headers=b)
    assert r.status_code == 404


# ---- quiz results -----------------------------------------------------------
def test_quiz_result_score_is_derived_server_side():
    h = _auth(_login())
    r = client.post("/api/app/quiz-results",
                    json={"totalQuestions": 10, "correctCount": 7,
                          "subject": "ریاضی", "weaknesses": ["تابع ترکیبی"],
                          "score": 100},   # a client-sent score is ignored
                    headers=h)
    assert r.status_code == 200
    assert r.json()["score"] == 70
    assert r.json()["weaknesses"] == ["تابع ترکیبی"]


def test_quiz_result_rejects_more_correct_than_total():
    h = _auth(_login())
    r = client.post("/api/app/quiz-results",
                    json={"totalQuestions": 5, "correctCount": 9}, headers=h)
    assert r.status_code == 400
    assert r.json()["error"]["details"]["code"] == "INVALID_QUIZ_RESULT"


def test_quiz_results_are_listed_newest_first_and_scoped():
    a = _auth(_login("09120000001"))
    b = _auth(_login("09120000002"))
    client.post("/api/app/quiz-results",
                json={"totalQuestions": 10, "correctCount": 5}, headers=a)
    client.post("/api/app/quiz-results",
                json={"totalQuestions": 10, "correctCount": 9}, headers=a)
    assert len(client.get("/api/app/quiz-results", headers=a).json()["results"]) == 2
    assert client.get("/api/app/quiz-results", headers=b).json()["results"] == []


# ---- notifications ----------------------------------------------------------
def _seed_notification(user_id, title="زمان مرور", read=False):
    db = _TestSession()
    try:
        row = Notification(user_id=user_id, type="review", title=title,
                           payload={"body": "الان بهترین زمان مرور است."}, read=read)
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def test_notifications_list_read_and_delete():
    h = _auth(_login())
    uid = _user_id(h)
    nid = _seed_notification(uid)

    body = client.get("/api/app/notifications", headers=h).json()
    assert body["unreadCount"] == 1
    assert body["notifications"][0]["body"] == "الان بهترین زمان مرور است."

    assert client.post(f"/api/app/notifications/{nid}/read",
                       headers=h).json()["read"] is True
    assert client.get("/api/app/notifications", headers=h).json()["unreadCount"] == 0

    assert client.delete(f"/api/app/notifications/{nid}", headers=h).status_code == 204
    assert client.get("/api/app/notifications", headers=h).json()["notifications"] == []


def test_notifications_read_all():
    h = _auth(_login())
    uid = _user_id(h)
    _seed_notification(uid, "یک")
    _seed_notification(uid, "دو")
    body = client.post("/api/app/notifications/read-all", headers=h).json()
    assert body["unreadCount"] == 0
    assert all(n["read"] for n in body["notifications"])


def test_cannot_touch_another_users_notification():
    a = _auth(_login("09120000001"))
    b = _auth(_login("09120000002"))
    nid = _seed_notification(_user_id(a))
    assert client.post(f"/api/app/notifications/{nid}/read", headers=b).status_code == 404
    assert client.delete(f"/api/app/notifications/{nid}", headers=b).status_code == 404
    # ...and it never appears in their list
    assert client.get("/api/app/notifications", headers=b).json()["notifications"] == []


# ---- achievements -----------------------------------------------------------
def test_achievements_start_locked_and_unlock_from_real_activity():
    h = _auth(_login())
    body = client.get("/api/app/achievements", headers=h).json()
    assert body["totalCount"] == xp_config.TOTAL_BADGES
    assert body["earnedCount"] == 0

    # one completed lesson unlocks "first_lesson"
    _award_lesson(h)
    body = client.get("/api/app/achievements", headers=h).json()
    earned = {a["code"] for a in body["achievements"] if a["earned"]}
    assert "first_lesson" in earned
    assert "lessons_10" not in earned


def test_accuracy_badge_needs_a_meaningful_sample():
    h = _auth(_login())
    # 100% accuracy, but only 5 questions — below the minimum sample
    client.post("/api/app/quiz-results",
                json={"totalQuestions": 5, "correctCount": 5}, headers=h)
    earned = {a["code"] for a in
              client.get("/api/app/achievements", headers=h).json()["achievements"]
              if a["earned"]}
    assert "accuracy_95" not in earned

    # cross the sample threshold while staying at 100%
    client.post("/api/app/quiz-results",
                json={"totalQuestions": 20, "correctCount": 20}, headers=h)
    earned = {a["code"] for a in
              client.get("/api/app/achievements", headers=h).json()["achievements"]
              if a["earned"]}
    assert "accuracy_95" in earned


# ---- profile aggregate ------------------------------------------------------
def test_profile_reflects_real_activity():
    h = _auth(_login())
    _award_lesson(h)
    client.post("/api/app/quiz-results",
                json={"totalQuestions": 10, "correctCount": 8}, headers=h)
    s = _start_focus(h, planned=3600)
    _backdate(s["id"], seconds=3600)
    client.patch(f"/api/app/focus/sessions/{s['id']}",
                 json={"status": "completed", "elapsedSeconds": 3600}, headers=h)

    p = client.get("/api/app/profile", headers=h).json()
    assert p["totalXp"] == 55                      # 30 lesson + 25 focus
    assert p["currentStreakDays"] == 1
    labels = {s["label"]: s["value"] for s in p["stats"]}
    assert labels["روز پیاپی"] == "1"
    assert labels["ساعت تمرکز"] == "1"
    assert labels["دقت آزمون"] == "80٪"
    assert p["totalAchievementCount"] == xp_config.TOTAL_BADGES
    # newest-first activity feed, labelled in Persian
    assert p["activities"][0]["title"] == "جلسه تمرکز کامل"


def test_profile_of_a_fresh_account_is_all_zeroes():
    h = _auth(_login())
    p = client.get("/api/app/profile", headers=h).json()
    assert p["totalXp"] == 0
    assert p["currentLevel"] == 1
    assert p["activities"] == []
    assert p["earnedAchievementCount"] == 0
    assert {s["label"]: s["value"] for s in p["stats"]}["دقت آزمون"] == "0٪"


def test_starting_a_session_abandons_a_paused_one():
    h = _auth(_login())
    old = _start_focus(h)
    r = client.patch(f"/api/app/focus/sessions/{old['id']}",
                     json={"status": "paused"}, headers=h)
    assert r.status_code == 200, r.text
    _start_focus(h)
    sessions = {s["id"]: s["status"] for s in
                client.get("/api/app/focus/sessions", headers=h).json()["sessions"]}
    assert sessions[old["id"]] == "abandoned"


def test_paused_sessions_cannot_stack_xp_awards():
    h = _auth(_login())
    ids = []
    for _ in range(4):
        s = _start_focus(h, planned=600)
        r = client.patch(f"/api/app/focus/sessions/{s['id']}",
                         json={"status": "paused"}, headers=h)
        assert r.status_code == 200, r.text
        ids.append(s["id"])
    for sid in ids:
        _backdate(sid, seconds=600)
    total = 0
    for sid in ids:
        r = client.patch(f"/api/app/focus/sessions/{sid}",
                         json={"status": "completed", "elapsedSeconds": 600}, headers=h)
        if r.status_code == 200:
            total += sum(a["awardedXp"] for a in r.json()["awards"])
    assert total <= xp_config.XP_VALUES["focus_session_completed"]
    assert client.get("/api/progress", headers=h).json()["totalXp"] == total
