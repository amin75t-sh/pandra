#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Server-evaluated learning-event -> XP wiring (spec §7).

The backend grades quiz answers against the stored correct_index and awards XP
itself; the client's correctness claim is never trusted. Covers correct/incorrect
grading, mistake-correction, idempotency, ownership, and lesson completion.
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth       # noqa: F401
import backend.app.models.roadmaps   # noqa: F401
import backend.app.models.progress   # noqa: F401
from backend.app.models.roadmaps import (
    Roadmap, RoadmapNode, RoadmapItemQuiz, RoadmapItemLesson)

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
    app.dependency_overrides[get_db] = _override_db   # win the shared-app override race
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _login(phone="09123456789") -> dict:
    """Returns the full verify-otp payload: {token, user:{id,...}}. (The service
    normalises the phone to E.164, so we read the id from here, not by phone.)"""
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()


def _auth(login: dict) -> dict:
    return {"Authorization": f"Bearer {login['token']}"}


_Q = [{"question": "q1", "options": ["a", "b", "c", "d"], "correct_index": 1,
       "explanation": "چون ب درست است", "difficulty": "medium", "source_chunk_ids": []}]


def _seed(user_id, *, questions=_Q, with_quiz=True, with_lesson=True,
          roadmap_id="rm1", node_id="nd1", create_roadmap=True, order=1):
    db = _TestSession()
    try:
        if create_roadmap:
            db.add(Roadmap(id=roadmap_id, user_id=user_id, user_request="x", role="student"))
        db.add(RoadmapNode(id=node_id, roadmap_id=roadmap_id, node_key=f"k{order}",
                           order=order, header="h"))
        if with_quiz:
            db.add(RoadmapItemQuiz(roadmap_id=roadmap_id, roadmap_node_id=node_id,
                                   questions=questions))
        if with_lesson:
            db.add(RoadmapItemLesson(roadmap_id=roadmap_id, roadmap_node_id=node_id))
        db.commit()
    finally:
        db.close()


def _answer(h, sel, qi=0, rm="rm1", nd="nd1"):
    return client.post(f"/api/roadmaps/{rm}/items/{nd}/quiz/answer",
                       json={"questionIndex": qi, "selectedIndex": sel}, headers=h)


def _progress_total(h) -> int:
    return client.get("/api/progress", headers=h).json()["totalXp"]


# ---- quiz grading + XP -----------------------------------------------------
def test_correct_answer_awards_exercise_xp_and_is_idempotent():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])
    body = _answer(h, 1).json()            # correct_index is 1
    assert body["correct"] is True
    assert body["correctIndex"] == 1
    assert body["explanation"]             # revealed only on a correct answer
    assert len(body["awards"]) == 1
    assert body["awards"][0]["awardedXp"] == 12   # medium
    assert _progress_total(h) == 12

    _answer(h, 1)                          # replay: idempotent, no extra XP
    assert _progress_total(h) == 12


def test_wrong_answer_earns_nothing_and_hides_explanation():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])
    body = _answer(h, 0).json()            # wrong (correct is 1)
    assert body["correct"] is False
    assert body["awards"] == []
    assert body["explanation"] is None
    assert _progress_total(h) == 0


def test_wrong_then_correct_grants_mistake_corrected():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])
    _answer(h, 3)                          # first attempt wrong
    body = _answer(h, 1).json()            # now correct -> exercise + correction
    assert body["correct"] is True
    awarded = sorted(a["awardedXp"] for a in body["awards"])
    assert awarded == [12, 15]             # exercise_correct_medium + mistake_corrected
    assert _progress_total(h) == 27


def test_answer_requires_auth():
    login = _login()
    _seed(login["user"]["id"])
    r = client.post("/api/roadmaps/rm1/items/nd1/quiz/answer",
                    json={"questionIndex": 0, "selectedIndex": 1})   # no token
    assert r.status_code == 401


def test_question_index_out_of_range():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])
    assert _answer(h, 1, qi=9).status_code == 400


def test_quiz_not_found():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"], with_quiz=False)
    assert _answer(h, 1).status_code == 404


def test_ownership_enforced():
    login = _login("09120000001"); h = _auth(login)
    _seed("some-other-user")               # roadmap owned by someone else
    assert _answer(h, 1).status_code == 404


def test_roadmap_reports_steps_without_a_quiz_yet():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"], with_quiz=False)
    db = _TestSession()
    db.get(RoadmapNode, "nd1").detail_status = "pending"
    db.commit(); db.close()
    node = client.get("/api/roadmaps/rm1", headers=h).json()["nodes"][0]
    assert node["has_quiz"] is False    # the quiz price is still ahead


# ---- lesson completion -----------------------------------------------------
def test_complete_lesson_awards_once():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])
    body = client.post("/api/roadmaps/rm1/items/nd1/complete", headers=h).json()
    assert body["completed"] is True
    assert body["awards"][0]["awardedXp"] == 30
    assert _progress_total(h) == 30

    client.post("/api/roadmaps/rm1/items/nd1/complete", headers=h)   # idempotent
    assert _progress_total(h) == 30


def test_roadmap_reports_which_steps_the_learner_completed():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])
    # The seeded node has no rag_task; as a not-yet-detailed node it serialises.
    db = _TestSession()
    db.get(RoadmapNode, "nd1").detail_status = "pending"
    db.commit(); db.close()
    node = client.get("/api/roadmaps/rm1", headers=h).json()["nodes"][0]
    assert node["completed"] is False
    assert node["has_lesson"] is True   # seeded with a generated lesson
    assert node["has_quiz"] is True     # …and a generated quiz (reopening is free)

    client.post("/api/roadmaps/rm1/items/nd1/complete", headers=h)
    node = client.get("/api/roadmaps/rm1", headers=h).json()["nodes"][0]
    assert node["completed"] is True
    card = client.get("/api/roadmaps", headers=h).json()[0]
    assert (card["node_count"], card["completed_count"]) == (1, 1)


@pytest.fixture
def _plan_allows_everything(monkeypatch):
    """The step lock is what's under test, not the plan wall in front of it."""
    from backend.app.services.billing.entitlement_service import EntitlementService
    monkeypatch.setattr(EntitlementService, "check", lambda *a, **k: None)


def test_a_later_step_stays_locked_until_the_earlier_one_is_done(_plan_allows_everything):
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])          # nd1: step 1, with a lesson
    db = _TestSession()
    db.add(RoadmapNode(id="nd2", roadmap_id="rm1", node_key="k2", order=2, header="h2",
                       detail_status="pending"))
    db.commit(); db.close()

    r = client.post("/api/roadmaps/rm1/items/nd2/detail", headers=h)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "STEP_LOCKED"


def test_a_step_already_opened_stays_open_ahead_of_the_current_one(_plan_allows_everything):
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"])
    _seed(login["user"]["id"], roadmap_id="rm1", node_id="nd2", with_quiz=False,
          create_roadmap=False, order=2)
    r = client.post("/api/roadmaps/rm1/items/nd2/lesson", headers=h, json={"regenerate": False})
    assert r.status_code == 200          # cached lesson, step 1 not finished


def test_complete_requires_generated_lesson():
    login = _login(); h = _auth(login)
    _seed(login["user"]["id"], with_lesson=False)
    r = client.post("/api/roadmaps/rm1/items/nd1/complete", headers=h)
    assert r.status_code == 404
