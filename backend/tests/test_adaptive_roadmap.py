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
import backend.app.models.billing            # noqa: F401
from backend.app.models.billing import Plan
from backend.app.services.adaptive_roadmap_service import (
    InvalidRoadmap, validate_candidate)
from backend.app.services import adaptive_roadmap_service as roadmap_mod
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.services.topic_skill_blueprint_service import build_topic_skill_blueprint
from backend.app.workers import adaptive_jobs as jobs_mod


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


def test_duplicate_planner_headers_still_create_distinct_node_skills():
    blueprint = build_topic_skill_blueprint({"nodes": [
        {"id": "intro", "header": "تمرین"},
        {"id": "review", "header": "تمرین"},
    ]}, "derivative")

    assert blueprint[0]["target_skill_id"] != blueprint[1]["target_skill_id"]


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
    db = _TestSession()
    # Session creation and roadmap/generate are gated (adaptive.generate) as
    # of Task 7 — a generous free plan keeps this file's API flow unmetered.
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"adaptive.generate": {"daily": 1000, "monthly": 10000}}))
    db.commit()
    db.close()
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _fake_structure)
    # the worker opens its own DB session (SessionLocal) — point it at the
    # same in-memory test engine so run_generation_job() sees the enqueued job
    monkeypatch.setattr(jobs_mod, "SessionLocal", _TestSession)
    yield


def _create_session(headers):
    body = {"book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
           "goal": "learn", "time_budget_minutes": 60}
    return client.post("/api/adaptive-sessions", headers=headers, json=body).json()["id"]


def _generate_roadmap(headers, session_id):
    """POST .../roadmap/generate now enqueues (202 + job_id) rather than
    generating synchronously. Run the worker inline — no live Redis/RQ
    involved, run_generation_job() is called directly — then read the
    resulting preview back."""
    r = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=headers)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["status"] == "queued"
    jobs_mod.run_generation_job(job["id"])
    job_status = client.get(f"/api/generation-jobs/{job['id']}", headers=headers).json()
    assert job_status["status"] == "succeeded", job_status
    return client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview",
                      headers=headers).json()


def test_generate_preview_activate_flow():
    headers = _auth()
    session_id = _create_session(headers)

    body = _generate_roadmap(headers, session_id)
    assert body["status"] == "preview"
    assert body["version"] == 1
    node_types = {n["node_type"] for n in body["nodes"]}
    assert {"learn", "practice", "assessment"} <= node_types

    session_after_generate = client.get(f"/api/adaptive-sessions/{session_id}",
                                        headers=headers).json()
    assert session_after_generate["status"] == "roadmap_review"

    activated = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate",
                            headers=headers,
                            json={"version_id": body["id"], "expected_version": 0})
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"

    session = client.get(f"/api/adaptive-sessions/{session_id}", headers=headers).json()
    assert session["status"] == "active"
    assert session["current_roadmap_version_id"] == body["id"]


def test_generated_roadmap_has_distinct_skill_targets_and_adaptive_reserve():
    headers = _auth()
    session_id = _create_session(headers)

    body = _generate_roadmap(headers, session_id)

    target_skills = [n["target_skill_id"] for n in body["nodes"]]
    assert len(set(target_skills)) == len(target_skills)
    assert body["nodes"][0]["prerequisite_skill_ids"] == []
    assert body["nodes"][1]["prerequisite_skill_ids"] == [target_skills[0]]
    assert body["total_minutes"] == 45
    assert sum(n["estimated_minutes"] for n in body["nodes"]) == 45


def test_thirty_minute_session_compacts_six_planner_nodes_to_fit_reserve(monkeypatch):
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", lambda *args, **kwargs: {
        "type": "roadmap_structure",
        "nodes": [
            {"id": f"n{index}", "order": index, "header": f"گام {index}"}
            for index in range(1, 7)
        ],
    })
    headers = _auth()
    response = client.post("/api/adaptive-sessions", headers=headers, json={
        "book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
        "goal": "learn", "time_budget_minutes": 30,
    })
    session_id = response.json()["id"]

    roadmap = _generate_roadmap(headers, session_id)

    assert len(roadmap["nodes"]) == 3
    assert roadmap["total_minutes"] == 15
    assert {node["node_type"] for node in roadmap["nodes"]} == {
        "learn", "practice", "assessment",
    }


def test_activation_unlocks_only_the_first_node():
    headers = _auth()
    session_id = _create_session(headers)
    preview = _generate_roadmap(headers, session_id)

    activated = client.post(
        f"/api/adaptive-sessions/{session_id}/roadmap/activate",
        headers=headers,
        json={"version_id": preview["id"], "expected_version": 0},
    )

    assert activated.status_code == 200, activated.text
    statuses = [n["status"] for n in activated.json()["nodes"]]
    assert statuses == ["ready", "locked", "locked"]


def test_active_roadmap_endpoint_requires_activation_first():
    headers = _auth()
    session_id = _create_session(headers)
    body = _generate_roadmap(headers, session_id)

    before = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/active", headers=headers)
    assert before.status_code == 404
    assert before.json()["error"]["code"] == "NO_ACTIVE_ROADMAP"

    client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate", headers=headers,
               json={"version_id": body["id"], "expected_version": 0})
    after = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/active", headers=headers)
    assert after.status_code == 200, after.text
    assert after.json()["id"] == body["id"]
    assert after.json()["status"] == "active"


def test_generate_enqueues_and_moves_session_to_roadmap_generating():
    headers = _auth()
    session_id = _create_session(headers)
    r = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=headers)
    assert r.status_code == 202
    session = client.get(f"/api/adaptive-sessions/{session_id}", headers=headers).json()
    assert session["status"] == "roadmap_generating"


def test_generation_failure_moves_session_to_action_required(monkeypatch):
    """Regression: LearningSession.status's own docstring says a roadmap
    failure lands on `action_required`, but nothing actually set it — a
    failed job left the session stuck reporting `roadmap_generating` forever,
    which is what `/app/roadmap` was showing (via sessionsToLibraryCards) as
    an endless "در حال ساخته شدن…" spinner with no way out."""
    def _boom(user_request, role="student", selected_book=None, selected_grade=None):
        raise RuntimeError("planner exploded")
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _boom)

    headers = _auth()
    session_id = _create_session(headers)
    r = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=headers)
    job = r.json()
    jobs_mod.run_generation_job(job["id"])

    job_status = client.get(f"/api/generation-jobs/{job['id']}", headers=headers).json()
    assert job_status["status"] == "failed"
    session = client.get(f"/api/adaptive-sessions/{session_id}", headers=headers).json()
    assert session["status"] == "action_required"


def test_retrying_a_failed_job_with_the_same_key_leaves_action_required_a_new_key_restarts(monkeypatch):
    """The route's `if job.status != "failed"` guard (adaptive_learning.py's
    generate_roadmap) must keep a same-key retry from flipping the session
    back to `roadmap_generating` for a job that's already dead — that would
    resurrect the endless-spinner bug the previous test fixes. A genuinely new
    attempt (fresh key, as `RoadmapReviewPage`'s retry button sends after
    clearing the stored one) must still work normally."""
    def _boom(user_request, role="student", selected_book=None, selected_grade=None):
        raise RuntimeError("planner exploded")
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _boom)

    headers = _auth()
    session_id = _create_session(headers)
    stale_key = {**headers, "Idempotency-Key": "stale-1"}
    r = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=stale_key)
    jobs_mod.run_generation_job(r.json()["id"])
    assert client.get(f"/api/adaptive-sessions/{session_id}", headers=headers).json()["status"] \
        == "action_required"

    # Same key as the failed attempt — RoadmapReviewPage.run() sends exactly
    # this on a page (re)load, before the user has clicked "retry".
    retry_same_key = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                                 headers=stale_key)
    assert retry_same_key.json()["status"] == "failed"
    assert client.get(f"/api/adaptive-sessions/{session_id}", headers=headers).json()["status"] \
        == "action_required", "a same-key replay of a dead job must not resurrect the spinner"

    # A fresh key — what the "تلاش دوباره" button sends after clearing the
    # stored one — must start a real new attempt.
    def _ok(user_request, role="student", selected_book=None, selected_grade=None):
        return {"type": "roadmap_structure", "nodes": [
            {"id": "n1", "order": 1, "header": "گام ۱"},
            {"id": "n2", "order": 2, "header": "گام ۲"},
        ]}
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _ok)

    fresh_key = {**headers, "Idempotency-Key": "fresh-1"}
    retry_new_key = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                                headers=fresh_key)
    assert retry_new_key.status_code == 202
    assert retry_new_key.json()["status"] != "failed"
    assert client.get(f"/api/adaptive-sessions/{session_id}", headers=headers).json()["status"] \
        == "roadmap_generating"


def test_generate_is_idempotent_on_same_key():
    headers = _auth()
    session_id = _create_session(headers)
    headers_with_key = {**headers, "Idempotency-Key": "retry-1"}
    first = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                        headers=headers_with_key)
    second = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                         headers=headers_with_key)
    assert first.json()["id"] == second.json()["id"]


def test_activate_rejects_stale_expected_version():
    headers = _auth()
    session_id = _create_session(headers)
    body = _generate_roadmap(headers, session_id)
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
    body = _generate_roadmap(owner, session_id)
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
    body = _generate_roadmap(headers, session_id)
    node_types = {n["node_type"] for n in body["nodes"]}
    assert node_types == {"learn", "practice", "assessment"}


def test_a_same_key_retry_gets_its_job_back_with_no_quota_left():
    """A client that lost the 202 and retries with its Idempotency-Key is
    asking for the job it already paid for, not a second one: the retry must
    not 402 because that payment spent the last unit."""
    headers = _auth()
    session_id = _create_session(headers)
    db = _TestSession()
    db.query(Plan).filter_by(id="free1").update(
        {"limits": {"adaptive.generate": {"daily": 1, "monthly": 10}}})
    db.commit()
    db.close()
    keyed = {**headers, "Idempotency-Key": "lost-202"}
    first = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=keyed)
    assert first.status_code == 202, first.text
    again = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate", headers=keyed)
    assert again.status_code == 202, again.text
    assert again.json()["id"] == first.json()["id"]
    fresh = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                        headers={**headers, "Idempotency-Key": "new"})
    assert fresh.status_code == 402
