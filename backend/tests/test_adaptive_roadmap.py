#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roadmap candidate validation (pure) and the generate/preview/activate API
flow (RAG retrieval and the structure planner are mocked, no network)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth              # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
from backend.app.services.adaptive_roadmap_service import (
    InvalidRoadmap, validate_candidate)
from backend.app.services import adaptive_roadmap_service as roadmap_mod
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService


# ---- pure validator tests ----------------------------------------------------
def node(key, minutes, node_type="learn", prerequisites=None, objective="x",
        chunks=("c1",)):
    return {"node_key": key, "estimated_minutes": minutes, "node_type": node_type,
            "prerequisites": list(prerequisites or []), "learning_objective": objective,
            "skill_ids": [key], "mastery_target": 70, "source_chunk_ids": list(chunks)}


def roadmap_candidate(nodes):
    return nodes


def test_rejects_cycle_and_over_budget():
    candidate = roadmap_candidate(nodes=[
        node("a", 40, prerequisites=["b"]),
        node("b", 40, prerequisites=["a"]),
    ])
    with pytest.raises(InvalidRoadmap) as error:
        validate_candidate(candidate, budget=60)
    assert set(error.value.codes) == {"DEPENDENCY_CYCLE", "TIME_BUDGET_EXCEEDED"}


def test_requires_learning_practice_and_assessment():
    with pytest.raises(InvalidRoadmap, match="MISSING_NODE_TYPE"):
        validate_candidate(roadmap_candidate(nodes=[node("a", 30, node_type="learn")]), 30)


def test_rejects_prerequisite_out_of_order():
    candidate = roadmap_candidate(nodes=[
        node("learn", 10, node_type="learn", prerequisites=["practice"]),
        node("practice", 10, node_type="practice"),
        node("assess", 10, node_type="assessment", prerequisites=["practice"]),
    ])
    with pytest.raises(InvalidRoadmap, match="PREREQUISITE_ORDER_INVALID"):
        validate_candidate(candidate, budget=60)


def test_valid_candidate_passes_through_unchanged():
    candidate = roadmap_candidate(nodes=[
        node("learn", 15, node_type="learn"),
        node("practice", 15, node_type="practice", prerequisites=["learn"]),
        node("assess", 15, node_type="assessment", prerequisites=["practice"]),
    ])
    assert validate_candidate(candidate, budget=60) == candidate


# ---- API flow -----------------------------------------------------------
_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)

_PHONE_SEQ = iter(range(9140000000, 9150000000))


def _auth():
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _fake_retrieve(self, rag_task, content_types=None, top_k=None):
    return {"retrieval_status": "sufficient", "retrieval_method": "vector(bge-m3)",
            "queries_used": rag_task.get("retrieval_queries", []),
            "filters_used": rag_task.get("filters", {}),
            "chunks": [{"chunk_id": "c1", "book": "ریاضی ۳", "chapter": "1",
                       "type": "concept", "score": 0.9, "text": "متن."}]}


def _fake_structure(user_request, role="student", selected_book=None, selected_grade=None):
    return {"type": "roadmap_structure", "nodes": [
        {"id": "n1", "order": 1, "header": "آموزش مفهوم"},
        {"id": "n2", "order": 2, "header": "تمرین"},
        {"id": "n3", "order": 3, "header": "سنجش"},
    ]}


@pytest.fixture(autouse=True)
def _mocks(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _fake_structure)
    yield


def _create_session(headers):
    body = {"book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
           "goal": "learn", "time_budget_minutes": 60}
    return client.post("/api/adaptive-sessions", headers=headers, json=body).json()["id"]


def test_generate_preview_activate_flow():
    headers = _auth()
    session_id = _create_session(headers)

    generated = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                            headers=headers)
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["status"] == "preview"
    assert body["version"] == 1
    node_types = {n["node_type"] for n in body["nodes"]}
    assert {"learn", "practice", "assessment"} <= node_types

    preview = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview",
                         headers=headers)
    assert preview.status_code == 200
    assert preview.json()["id"] == body["id"]

    activated = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate",
                            headers=headers,
                            json={"version_id": body["id"], "expected_version": 0})
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"

    session = client.get(f"/api/adaptive-sessions/{session_id}", headers=headers).json()
    assert session["status"] == "active"
    assert session["current_roadmap_version_id"] == body["id"]


def test_activate_rejects_stale_expected_version():
    headers = _auth()
    session_id = _create_session(headers)
    body = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                       headers=headers).json()
    stale = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate", headers=headers,
                        json={"version_id": body["id"], "expected_version": 5})
    assert stale.status_code == 409


def test_preview_404_before_generation():
    headers = _auth()
    session_id = _create_session(headers)
    r = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview", headers=headers)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "ROADMAP_VERSION_NOT_FOUND"


def test_roadmap_endpoints_ownership_enforced():
    owner, stranger = _auth(), _auth()
    session_id = _create_session(owner)
    body = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                       headers=owner).json()
    r = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=stranger)
    assert r.status_code == 404
    r = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview", headers=stranger)
    assert r.status_code == 404
    r = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate", headers=stranger,
                    json={"version_id": body["id"], "expected_version": 0})
    assert r.status_code == 404


def test_falls_back_when_planner_repeatedly_produces_invalid_output(monkeypatch):
    def bad_structure(user_request, role="student", selected_book=None, selected_grade=None):
        return {"type": "roadmap_structure", "nodes": [{"id": "only", "order": 1,
                                                         "header": "تک مرحله"}]}
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", bad_structure)
    headers = _auth()
    session_id = _create_session(headers)
    r = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=headers)
    assert r.status_code == 200, r.text
    node_types = {n["node_type"] for n in r.json()["nodes"]}
    assert node_types == {"learn", "practice", "assessment"}
