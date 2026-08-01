#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ownership tests for roadmap child resources (node detail, lesson, quiz).

These endpoints previously took no user at all, so any caller with a valid
roadmap/node id could read or trigger generation for someone else's roadmap.
The planner and lesson/quiz generators are mocked (no network)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth       # noqa: F401
import backend.app.models.roadmaps   # noqa: F401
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
    monkeypatch.setattr(planner_mod, "plan_roadmap", _fake_roadmap)
    yield


def _login(phone="09123456789") -> str:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]


def _auth(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def users():
    owner_headers = _auth(_login("09120000001"))
    stranger_headers = _auth(_login("09120000002"))
    return owner_headers, stranger_headers


@pytest.fixture
def owned_roadmap():
    def _create(owner_headers):
        body = {"user_request": "فصل اسید", "role": "student"}
        r = client.post("/api/roadmaps/generate", json=body, headers=owner_headers)
        rm = r.json()
        return rm["roadmap_id"], rm["nodes"][0]["id"]
    return _create


def test_other_user_cannot_hydrate_generate_or_read_lesson(users, owned_roadmap):
    owner_headers, stranger_headers = users
    roadmap_id, node_id = owned_roadmap(owner_headers)
    paths = [
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/detail", None),
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/lesson", {"regenerate": False}),
        ("get", f"/api/roadmaps/{roadmap_id}/items/{node_id}/lesson", None),
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/quiz", {"regenerate": False}),
        ("get", f"/api/roadmaps/{roadmap_id}/items/{node_id}/quiz", None),
    ]
    for method, path, body in paths:
        response = client.request(method.upper(), path, headers=stranger_headers, json=body)
        assert response.status_code == 404, (method, path, response.text)
        assert response.json()["error"]["code"] in ("ROADMAP_NOT_FOUND", "ROADMAP_NODE_NOT_FOUND")


def test_unauthenticated_caller_is_rejected(owned_roadmap, users):
    owner_headers, _ = users
    roadmap_id, node_id = owned_roadmap(owner_headers)
    paths = [
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/detail", None),
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/lesson", {"regenerate": False}),
        ("get", f"/api/roadmaps/{roadmap_id}/items/{node_id}/lesson", None),
        ("post", f"/api/roadmaps/{roadmap_id}/items/{node_id}/quiz", {"regenerate": False}),
        ("get", f"/api/roadmaps/{roadmap_id}/items/{node_id}/quiz", None),
    ]
    for method, path, body in paths:
        response = client.request(method.upper(), path, json=body)
        assert response.status_code == 401, (method, path, response.text)


def test_owner_can_still_hydrate_own_node(users, owned_roadmap):
    owner_headers, _ = users
    roadmap_id, node_id = owned_roadmap(owner_headers)
    response = client.post(f"/api/roadmaps/{roadmap_id}/items/{node_id}/detail",
                           headers=owner_headers)
    # already 'ready' from /generate, so this is a no-op cache hit, not a 404
    assert response.status_code == 200
