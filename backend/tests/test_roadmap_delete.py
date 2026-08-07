#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DELETE /api/roadmaps/{id} — ownership, cascade, and what must survive.

The child tables declare ondelete="CASCADE" but SQLite ignores that without
PRAGMA foreign_keys=ON (which this app never sets), so the cascade is done in
the repository and has to be tested rather than assumed. quiz_results must NOT
be swept up: those rows are the learner's XP/accuracy history.

Roadmaps are seeded straight into the DB rather than through
/api/roadmaps/generate: that route runs the evidence-first pipeline, which needs
a live LLM. Delete is what's under test here, not create.
"""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth       # noqa: F401
import backend.app.models.roadmaps   # noqa: F401
import backend.app.models.tutor      # noqa: F401
import backend.app.models.account    # noqa: F401
from backend.app.models.roadmaps import (Roadmap, RoadmapNode, RoadmapItemLesson,
                                         RoadmapItemQuiz, RoadmapReplacement)
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.models.account import QuizResult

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


client = TestClient(app)


@pytest.fixture(autouse=True)
def _setup():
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


def _me(headers) -> str:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _seed_roadmap(user_id=None, session_id=None) -> tuple[str, str]:
    """Insert a roadmap with one node. Returns (roadmap_id, node_id)."""
    db = _TestSession()
    rm = Roadmap(user_id=user_id, session_id=session_id, user_request="فصل اسید",
                 roadmap_title="مسیر اسید و باز", roadmap_summary="خلاصه")
    db.add(rm)
    db.flush()
    node = RoadmapNode(roadmap_id=rm.id, node_key="n1", order=1, header="اسید چیست",
                       description="د", learning_goal="ه",
                       rag_task={"action": "explain_step_by_step",
                                 "retrieval_query": "اسید",
                                 "retrieval_queries": ["اسید"]})
    db.add(node)
    db.commit()
    ids = (rm.id, node.id)
    db.close()
    return ids


def test_owner_can_delete_and_it_disappears_from_the_library():
    h = _auth(_login())
    rid, _ = _seed_roadmap(user_id=_me(h))
    assert client.get("/api/roadmaps", headers=h).json() != []
    assert client.delete(f"/api/roadmaps/{rid}", headers=h).status_code == 204
    assert client.get(f"/api/roadmaps/{rid}", headers=h).status_code == 404
    assert client.get("/api/roadmaps", headers=h).json() == []


def test_deleting_twice_is_a_clean_404():
    h = _auth(_login())
    rid, _ = _seed_roadmap(user_id=_me(h))
    client.delete(f"/api/roadmaps/{rid}", headers=h)
    r = client.delete(f"/api/roadmaps/{rid}", headers=h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "ROADMAP_NOT_FOUND"


def test_another_user_cannot_delete_it():
    ha = _auth(_login("09120000001"))
    hb = _auth(_login("09120000002"))
    rid, _ = _seed_roadmap(user_id=_me(ha))
    r = client.delete(f"/api/roadmaps/{rid}", headers=hb)
    assert r.status_code == 404 and r.json()["error"]["code"] == "ROADMAP_NOT_FOUND"
    assert client.get(f"/api/roadmaps/{rid}", headers=ha).status_code == 200   # untouched


def test_anonymous_cannot_delete_an_ownerless_roadmap():
    """get_roadmap lets anyone READ an ownerless legacy roadmap; that must never
    extend to deleting it."""
    rid, _ = _seed_roadmap(session_id="sess-1")
    assert client.delete(f"/api/roadmaps/{rid}").status_code == 401
    assert client.get(f"/api/roadmaps/{rid}").status_code == 200


def test_children_are_removed_and_quiz_history_survives():
    h = _auth(_login())
    user_id = _me(h)
    rid, node_id = _seed_roadmap(user_id=user_id)
    db = _TestSession()
    db.add_all([
        RoadmapItemLesson(roadmap_id=rid, roadmap_node_id=node_id, title="درس"),
        RoadmapItemQuiz(roadmap_id=rid, roadmap_node_id=node_id, questions=[]),
        RoadmapReplacement(legacy_roadmap_id=rid, status="completed"),
        QuizResult(user_id=user_id, roadmap_id=rid, node_id=node_id,
                   total_questions=5, correct_count=4, score=80),
    ])
    db.commit()
    db.close()

    assert client.delete(f"/api/roadmaps/{rid}", headers=h).status_code == 204

    db = _TestSession()
    for model in (RoadmapNode, RoadmapItemLesson, RoadmapItemQuiz):
        assert db.scalars(select(model).where(model.roadmap_id == rid)).all() == []
    assert db.scalars(select(RoadmapReplacement)
                      .where(RoadmapReplacement.legacy_roadmap_id == rid)).all() == []
    # the learner's own history is not the roadmap's to delete
    assert len(db.scalars(select(QuizResult).where(QuizResult.roadmap_id == rid)).all()) == 1
    db.close()


def test_tutor_suggestion_stops_linking_to_a_deleted_roadmap():
    h = _auth(_login())
    user_id = _me(h)
    rid, _ = _seed_roadmap(user_id=user_id)
    db = _TestSession()
    session = TutorSession(user_id=user_id, subject="شیمی")
    db.add(session)
    db.flush()
    msg = TutorMessage(session_id=session.id, author="ai", text="پیشنهاد",
                       roadmap_suggestion_status="created", linked_roadmap_id=rid)
    db.add(msg)
    db.commit()
    msg_id = msg.id
    db.close()

    assert client.delete(f"/api/roadmaps/{rid}", headers=h).status_code == 204

    db = _TestSession()
    assert db.get(TutorMessage, msg_id).linked_roadmap_id is None
    db.close()
