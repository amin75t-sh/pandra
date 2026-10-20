#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Level & XP system tests (spec §14 acceptance criteria).

Covers: exact-once award + idempotency (crit. 2), daily cap under repeated awards
(crit. 4), level-up flag (crit. 5), progress + event history (crit. 6/7), unknown
event rejection, auth, plus unit tests for the level curve and streak logic.
No network: the XP system is deterministic and self-contained.
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth       # noqa: F401  users / otp / tokens
import backend.app.models.progress   # noqa: F401  user_progress / xp_events / badges
from backend.app import xp_config
from backend.app.errors import APIError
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
    # Re-assert OUR db override each test: other test modules register their own
    # get_db override on the shared `app` at import time, and the last import wins
    # globally, so without this our tests would run against another module's engine.
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _login(phone="09123456789") -> str:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]


def _auth(t):
    return {"Authorization": f"Bearer {t}"}


def _uid(headers) -> str:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _award(user_id, event_type, idem, **extra):
    """Award straight through the service: XP is server-side only (no HTTP route)."""
    db = _TestSession()
    try:
        return ProgressService(ProgressRepository(db)).award(
            user_id, event_type=event_type, idempotency_key=idem, **extra)
    finally:
        db.close()


def test_xp_events_route_is_gone():
    h = _auth(_login())
    r = client.post("/api/progress/xp-events",
                    json={"eventType": "daily_challenge_completed", "idempotencyKey": "x"},
                    headers=h)
    assert r.status_code in (404, 405)


# ---- API: award + idempotency (crit. 2) ------------------------------------
def test_medium_exercise_awards_12_once_and_dedupes():
    uid = _uid(_auth(_login()))
    body = _award(uid, "exercise_correct_medium", "exercise:att1:correct",
                  metadata={"difficulty": "medium", "usedHint": False})
    assert body["awardedXp"] == 12
    assert body["totalXp"] == 12
    assert body["capApplied"] is False

    # replay with the SAME idempotency key -> no additional XP
    r2 = _award(uid, "exercise_correct_medium", "exercise:att1:correct")
    assert r2["totalXp"] == 12                   # unchanged
    assert r2["eventId"] == body["eventId"]      # original event returned


def test_unknown_event_type_is_rejected():
    uid = _uid(_auth(_login()))
    with pytest.raises(APIError) as ei:
        _award(uid, "sent_a_chat_message", "chat:1")
    assert ei.value.status_code == 400


# ---- API: daily cap (crit. 4) ----------------------------------------------
def test_daily_cap_partial_then_blocked():
    h = _auth(_login())
    uid = _uid(h)
    # 7 hard = 140 (under the 150 cap)
    for i in range(7):
        r = _award(uid, "exercise_correct_hard", f"hard:{i}")
        assert r["capApplied"] is False
    assert client.get("/api/progress", headers=h).json()["dailyXpEarned"] == 140

    # 8th hard (20) -> only 10 remain -> partial award, cap flagged
    r8 = _award(uid, "exercise_correct_hard", "hard:8")
    assert r8["awardedXp"] == 10
    assert r8["capApplied"] is True
    assert r8["dailyXpEarned"] == 150

    # 9th -> nothing left, recorded with awarded 0 + cap flag
    r9 = _award(uid, "exercise_correct_hard", "hard:9")
    assert r9["awardedXp"] == 0
    assert r9["capApplied"] is True
    assert r9["dailyXpEarned"] == 150


# ---- API: level-up (crit. 5) -----------------------------------------------
def test_level_up_flag_fires_once_on_threshold():
    h = _auth(_login())
    uid = _uid(h)
    # level 2 starts at 100 cumulative XP; 5 hard (20 each) = 100
    leveled = []
    for i in range(5):
        body = _award(uid, "exercise_correct_hard", f"lvl:{i}")
        leveled.append(body["leveledUp"])
    assert leveled == [False, False, False, False, True]   # only the crossing award
    prog = client.get("/api/progress", headers=h).json()
    assert prog["totalXp"] == 100
    assert prog["currentLevel"] == 2


# ---- API: progress + event history (crit. 6/7) -----------------------------
def test_progress_and_event_history():
    h = _auth(_login())
    _award(_uid(h), "lesson_completed", "lesson:L1:done", lesson_id="L1")
    prog = client.get("/api/progress", headers=h).json()
    assert prog["totalXp"] == 30
    assert prog["currentLevel"] == 1
    assert prog["dailyXpCap"] == 150
    assert prog["currentStreakDays"] == 1

    evs = client.get("/api/progress/events?limit=5", headers=h).json()["events"]
    assert len(evs) == 1
    assert evs[0]["eventType"] == "lesson_completed"
    assert evs[0]["awardedXp"] == 30
    # anti-fraud internals are never exposed
    assert "idempotencyKey" not in evs[0] and "requestedXp" not in evs[0]


# ---- unit: level curve -----------------------------------------------------
def test_level_curve_boundaries():
    assert xp_config.level_for_xp(0) == 1
    assert xp_config.level_for_xp(99) == 1
    assert xp_config.level_for_xp(100) == 2       # exactly at the threshold
    assert xp_config.level_for_xp(249) == 2
    assert xp_config.level_for_xp(250) == 3
    assert xp_config.level_for_xp(3000) == 10
    assert xp_config.level_for_xp(99999) == 10    # capped at max level
    assert xp_config.next_level_min_xp(10) is None
    assert xp_config.xp_to_next_level(3000) is None
    assert xp_config.xp_to_next_level(100) == 150  # 250 - 100


# ---- unit: streak logic ----------------------------------------------------
def test_streak_advances_same_day_consecutive_and_reset():
    db = _TestSession()
    try:
        svc = ProgressService(ProgressRepository(db))
        prog = svc.repo.get_or_create_progress("u-streak")
        d = date(2026, 1, 10)
        svc._advance_streak(prog, d)
        assert prog.current_streak_days == 1
        svc._advance_streak(prog, d)                       # same day -> unchanged
        assert prog.current_streak_days == 1
        svc._advance_streak(prog, d + timedelta(days=1))   # next day -> +1
        assert prog.current_streak_days == 2
        svc._advance_streak(prog, d + timedelta(days=5))   # gap -> reset
        assert prog.current_streak_days == 1
        assert prog.longest_streak_days == 2               # remembered the peak
    finally:
        db.close()
