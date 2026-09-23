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
import backend.app.models.billing           # noqa: F401
from backend.app.models.roadmaps import Roadmap, RoadmapNode, RoadmapItemQuiz
from backend.app.models.progress import XpEvent, QuizAnswerAttempt
from backend.app.models.billing import Plan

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
    db = _TestSession()
    # GET /api/daily-challenge is check-only gated (daily_challenge) as of
    # Task 7 — a generous free plan keeps this file's flows unmetered.
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"daily_challenge": {"daily": 1000, "monthly": 10000}}))
    db.commit()
    db.close()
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
    """3 distinct quizzed nodes + 2 lesson_completed events for the first two +
    1 uncorrected wrong answer on the third — enough for the generator to build a
    challenge (2 recent + 1 weak topic)."""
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
        # weak topic: uncorrected wrong answer on n3
        db.add(QuizAnswerAttempt(user_id=user_id, roadmap_node_id="n3", question_index=0,
                                 selected_index=1, is_correct=False, created_at=base))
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
