#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roadmap ownership/association tests for the authenticated app flow.

Verifies that:
  * a roadmap created with a bearer token is associated with that user,
  * list/detail are scoped to the current user when authenticated,
  * unauthenticated (legacy/dev) callers keep the session_id-based behavior.
The planner is mocked (no network)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth       # noqa: F401
import backend.app.models.roadmaps   # noqa: F401
import backend.app.models.billing    # noqa: F401
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.services import roadmap_planner_service as planner_mod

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


def _fake_roadmap(user_request, role="student", selected_book=None, selected_grade=None):
    return {"type": "learning_roadmap", "user_request": user_request,
            "detected_subject": "شیمی", "detected_book": selected_book,
            "detected_grade": selected_grade,
            "detected_scope": {"chapter": "1", "lesson": None, "topic": "اسید"},
            "roadmap_title": "مسیر اسید و باز", "roadmap_summary": "خلاصه",
            "level": "beginner", "next_action_label": "شروع",
            "nodes": [{"id": "n1", "order": 1, "header": "اسید چیست",
                       "description": "د", "learning_goal": "ه", "prerequisites": [],
                       "estimated_difficulty": "easy", "content_types_to_retrieve": ["concept"],
                       "rag_task": {"action": "explain_step_by_step",
                                    "retrieval_query": "اسید", "retrieval_queries": ["اسید"],
                                    "filters": {"subject": "شیمی"}, "instruction_for_click": "x"},
                       "completion_check": "c"}]}


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    # A generous free plan: this module tests ownership/association, not
    # billing caps, so the gated roadmap routes need a plan that never locks.
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    monkeypatch.setattr(planner_mod, "plan_roadmap", _fake_roadmap)
    yield


def _login(phone="09123456789") -> str:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]


def _auth(t):
    return {"Authorization": f"Bearer {t}"}


def _create(headers=None, body=None):
    return client.post("/api/roadmaps/generate",
                       json=body or {"user_request": "فصل اسید", "role": "student"},
                       headers=headers or {})


def test_authenticated_create_is_owned_and_listed():
    h = _auth(_login())
    rid = _create(h).json()["roadmap_id"]
    # list (authenticated) returns only this user's roadmaps, incl. the new one
    ids = [r["roadmap_id"] for r in client.get("/api/roadmaps", headers=h).json()]
    assert rid in ids


def test_list_scoped_per_user():
    ha = _auth(_login("09120000001"))
    hb = _auth(_login("09120000002"))
    _create(ha)
    assert client.get("/api/roadmaps", headers=hb).json() == []       # B sees none
    assert len(client.get("/api/roadmaps", headers=ha).json()) == 1    # A sees own


def test_detail_ownership_enforced():
    ha = _auth(_login("09120000001"))
    hb = _auth(_login("09120000002"))
    rid = _create(ha).json()["roadmap_id"]
    assert client.get(f"/api/roadmaps/{rid}", headers=ha).status_code == 200
    r = client.get(f"/api/roadmaps/{rid}", headers=hb)
    assert r.status_code == 404 and r.json()["error"]["code"] == "ROADMAP_NOT_FOUND"


def test_unauthenticated_flow_still_works():
    # no token: create + list by session_id (legacy/dev behavior) unaffected
    body = {"user_request": "فصل اسید", "role": "student", "session_id": "sess-1"}
    rid = _create(body=body).json()["roadmap_id"]
    rows = client.get("/api/roadmaps", params={"session_id": "sess-1"}).json()
    assert [r["roadmap_id"] for r in rows] == [rid]
    # and an ownerless roadmap is still readable without a token
    assert client.get(f"/api/roadmaps/{rid}").status_code == 200
