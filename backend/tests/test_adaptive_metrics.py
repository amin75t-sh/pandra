#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Feature flags (public gate, adaptation kill switch, topic allowlist) and
sanitized telemetry events. RAG retrieval and the lesson/quiz generators are
mocked (no network); the durable queue's worker runs inline (no live Redis)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.config import settings
from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth               # noqa: F401
import backend.app.models.adaptive_learning   # noqa: F401
import backend.app.models.billing             # noqa: F401
from backend.app.models.billing import Plan
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import CreateSessionRequest
from backend.app.services.adaptive_metrics import metrics
from backend.app.services.mastery_service import MasteryState
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.services import adaptive_roadmap_service as roadmap_mod
from backend.app.services import diagnostic_service as diag_mod
from backend.app.services import adaptive_lesson_service as lesson_mod
from backend.app.workers import adaptive_jobs as jobs_mod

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
_PHONE_SEQ = iter(range(9180000000, 9190000000))


def _auth():
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


_QUESTIONS = [
    {"question": "مشتق ثابت چیست؟", "options": ["صفر", "یک", "متغیر", "نامعلوم"],
     "correct_index": 0, "explanation": "طبق متن.", "difficulty": "easy",
     "source_chunk_ids": ["c1"]},
    {"question": "قاعده توان چیست؟", "options": ["الف", "ب", "پ", "ت"],
     "correct_index": 2, "explanation": "طبق متن.", "difficulty": "medium",
     "source_chunk_ids": ["c1"]},
]


def _fake_retrieve(self, rag_task, content_types=None, top_k=None):
    return {"retrieval_status": "sufficient", "retrieval_method": "vector(bge-m3)",
            "queries_used": [], "filters_used": {},
            "chunks": [{"chunk_id": "c1", "book": "ریاضی ۳", "chapter": "1", "score": 0.9,
                       "text": "متن مشتق.", "page_start": 65, "page_end": 65}]}


def _fake_diagnostic_quiz(payload):
    return {"type": "roadmap_item_quiz", "roadmap_item_id": payload["roadmap_item"]["id"],
            "questions": _QUESTIONS, "context_status": "sufficient",
            "grounding_status": "fully_grounded", "suggested_retrieval_queries": []}


def _fake_structure(user_request, role="student", selected_book=None, selected_grade=None):
    return {"type": "roadmap_structure", "nodes": [
        {"id": "n1", "order": 1, "header": "آموزش مفهوم"},
        {"id": "n2", "order": 2, "header": "تمرین"},
        {"id": "n3", "order": 3, "header": "سنجش"},
    ]}


def _fake_generate_lesson(payload):
    return {"type": "textbook_lesson_from_roadmap_item", "roadmap_item_id": "x",
            "title": "مشتق", "student_level": "beginner", "short_intro": "مقدمه",
            "lesson_steps": [{"step_number": 1, "header": "تعریف", "explanation": "توضیح",
                             "source_chunk_ids": ["c1"]}],
            "sources": [{"book": "ریاضی ۳", "chapter": "1", "page_start": 65, "page_end": 65,
                        "chunk_id": "c1"}],
            "evidence_map": [{"lesson_step_number": 1, "supported_by_chunk_ids": ["c1"]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "rag_context_request": None, "suggested_retrieval_queries": []}


def _fake_generate_lesson_quiz(payload):
    return {"type": "roadmap_item_quiz", "roadmap_item_id": "x",
            "questions": [{"question": "چیست؟", "options": ["الف", "ب", "پ", "ت"],
                          "correct_index": 1, "explanation": "e", "difficulty": "easy",
                          "source_chunk_ids": ["c1"]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "suggested_retrieval_queries": []}


@pytest.fixture(autouse=True)
def _mocks(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    # Session creation and generation routes are gated (adaptive.generate)
    # as of Task 7 — a generous free plan keeps this file's flows unmetered.
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"adaptive.generate": {"daily": 1000, "monthly": 10000}}))
    db.commit()
    db.close()
    metrics.clear()
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    monkeypatch.setattr(diag_mod, "generate_quiz", _fake_diagnostic_quiz)
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _fake_structure)
    monkeypatch.setattr(lesson_mod, "generate_lesson", _fake_generate_lesson)
    monkeypatch.setattr(lesson_mod, "generate_quiz", _fake_generate_lesson_quiz)
    monkeypatch.setattr(jobs_mod, "SessionLocal", _TestSession)
    yield


def _create_session(headers, **overrides):
    body = {"book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
           "goal": "learn", "time_budget_minutes": 60}
    body.update(overrides)
    return client.post("/api/adaptive-sessions", headers=headers, json=body)


def _run_job(headers, job_id):
    jobs_mod.run_generation_job(job_id)
    status = client.get(f"/api/generation-jobs/{job_id}", headers=headers).json()
    assert status["status"] == "succeeded", status
    return status


def _generate_and_activate_roadmap(headers, session_id):
    job = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                      headers=headers).json()
    _run_job(headers, job["id"])
    preview = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview",
                         headers=headers).json()
    activated = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate",
                            headers=headers,
                            json={"version_id": preview["id"], "expected_version": 0})
    assert activated.status_code == 200, activated.text
    return activated.json()


def _no_banned_text(event: dict) -> None:
    banned = {"phone", "answer", "prompt", "explanation", "text"}
    assert not (set(event) & banned), f"leaked field(s): {set(event) & banned}"


# ---- feature flag gate -------------------------------------------------------
def test_disabled_feature_returns_not_found(monkeypatch):
    monkeypatch.setattr(settings, "ADAPTIVE_LEARNING_ENABLED", False)
    headers = _auth()
    r = _create_session(headers)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "ADAPTIVE_LEARNING_DISABLED"


# ---- topic allowlist ----------------------------------------------------------
def test_topic_allowlist_rejects_topics_outside_the_rollout(monkeypatch):
    monkeypatch.setattr(settings, "ADAPTIVE_ALLOWED_TOPIC_IDS", ["derivative"])
    headers = _auth()
    blocked = _create_session(headers, topic_id="algebra")
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "TOPIC_NOT_IN_ROLLOUT"
    allowed = _create_session(headers, topic_id="derivative")
    assert allowed.status_code == 201


def test_empty_allowlist_means_no_restriction():
    headers = _auth()
    assert _create_session(headers, topic_id="anything").status_code == 201


# ---- adaptation kill switch ---------------------------------------------------
def test_adaptation_kill_switch_blocks_proposals_but_not_session_creation(monkeypatch):
    monkeypatch.setattr(settings, "ADAPTIVE_ADAPTATION_ENABLED", False)
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    assert session_id  # session creation still works

    _generate_and_activate_roadmap(headers, session_id)
    r = client.post(f"/api/adaptive-sessions/{session_id}/adaptation-proposals/generate",
                    headers=headers)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "ADAPTATION_DISABLED"


# ---- session_created ----------------------------------------------------------
def test_session_created_metric_is_sanitized():
    headers = _auth()
    body = _create_session(headers).json()
    event = metrics.last("session_created")
    assert event["session_id"] == body["id"]
    assert event["topic_id"] == "derivative"
    assert event["goal"] == "learn"
    assert event["time_budget_minutes"] == 60
    _no_banned_text(event)


# ---- diagnostic_completed -------------------------------------------------------
def test_diagnostic_completed_metric_has_no_answer_text():
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    started = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                          headers=headers).json()
    answers = [{"question_id": q["id"], "answer": 0} for q in started["questions"]]
    result = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/submit",
                         headers=headers, json={"answers": answers})
    assert result.status_code == 200, result.text

    event = metrics.last("diagnostic_completed")
    assert event["session_id"] == session_id
    assert event["diagnostic_id"] == result.json()["id"]
    assert event["num_questions"] == len(_QUESTIONS)
    assert event["duration_seconds"] >= 0
    _no_banned_text(event)


# ---- roadmap_activated ----------------------------------------------------------
def test_roadmap_activated_metric():
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    activated = _generate_and_activate_roadmap(headers, session_id)

    event = metrics.last("roadmap_activated")
    assert event["session_id"] == session_id
    assert event["version_id"] == activated["id"]
    assert event["roadmap_version"] == activated["version"]
    assert event["total_minutes"] == activated["total_minutes"]


# ---- stage_completed / mastery_reached -------------------------------------------
def _create_session_and_node(headers):
    session_id = _create_session(headers).json()["id"]
    job = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                      headers=headers).json()
    _run_job(headers, job["id"])
    preview = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview",
                         headers=headers).json()
    client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate", headers=headers,
               json={"version_id": preview["id"], "expected_version": 0})
    return session_id, preview["nodes"][0]["id"]


def _current_question_stage(headers, session_id, node_id):
    job = client.post(f"/api/adaptive-sessions/{session_id}/nodes/{node_id}/lesson",
                      headers=headers).json()
    _run_job(headers, job["id"])
    current = client.get(f"/api/adaptive-sessions/{session_id}/lesson/current",
                         headers=headers).json()
    return next(s for s in current["stages"] if s["kind"] == "question")


def test_stage_completed_metric_on_correct_answer():
    headers = _auth()
    session_id, node_id = _create_session_and_node(headers)
    stage = _current_question_stage(headers, session_id, node_id)

    r = client.post(f"/api/adaptive-sessions/{session_id}/stages/{stage['id']}/attempts",
                    headers=headers, json={"answer": {"choice": 1}})
    assert r.status_code == 200, r.text
    assert r.json()["next_action"] == "continue"

    event = metrics.last("stage_completed")
    assert event["session_id"] == session_id
    assert event["stage_id"] == stage["id"]
    assert event["kind"] == "question"
    assert event["is_correct"] is True
    assert event["attempt_number"] == 1
    _no_banned_text(event)


def test_mastery_reached_metric_contains_no_answer_text():
    headers = _auth()
    session_id, node_id = _create_session_and_node(headers)
    stage = _current_question_stage(headers, session_id, node_id)

    # seed mastery just under the "mastered" threshold so one more correct
    # micro-check (weight 0.30) crosses it deterministically, without
    # needing 6 separate lesson generations through the real weighting curve
    db = _TestSession()
    repo = AdaptiveLearningRepository(db)
    node = repo.get_owned_node(node_id, _user_id_for(session_id, db))
    for skill_id in node.skill_ids:
        repo.save_mastery_state(session_id, skill_id, MasteryState(80.0, 0.6, 1))
    db.close()

    r = client.post(f"/api/adaptive-sessions/{session_id}/stages/{stage['id']}/attempts",
                    headers=headers, json={"answer": {"choice": 1}})
    assert r.status_code == 200, r.text

    event = metrics.last("mastery_reached")
    assert event is not None, "expected a mastery_reached event"
    assert {"session_id", "topic_id", "skill_id", "score", "confidence",
           "duration_seconds"} <= set(event)
    assert event["session_id"] == session_id
    assert event["score"] >= 85.0
    _no_banned_text(event)


def _user_id_for(session_id, db):
    from backend.app.models.adaptive_learning import LearningSession
    return db.get(LearningSession, session_id).user_id


# ---- adaptation_applied ----------------------------------------------------------
def test_adaptation_applied_metric():
    """Builds the active roadmap directly so this metric contract test stays
    isolated from planner, worker, and generation-flow behavior."""
    headers = _auth()
    token = headers["Authorization"].split(" ", 1)[1]
    db = _TestSession()
    from backend.app.services.auth_service import AuthService
    from backend.app.repositories.auth_repository import AuthRepository
    user = AuthService(AuthRepository(db)).resolve_token(token)
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, CreateSessionRequest(
        book_id="math-12", chapter_id="c5", topic_id="derivative",
        goal="learn", time_budget_minutes=90))
    nodes = [
        {"node_key": "learn", "order": 1, "skill_ids": ["algebra-intro"],
         "target_skill_id": "algebra-intro", "prerequisite_skill_ids": [],
         "learning_objective": "learn", "node_type": "learn", "estimated_minutes": 20,
         "prerequisites": [], "mastery_target": 70, "source_chunk_ids": ["c1"]},
        {"node_key": "practice", "order": 2, "skill_ids": ["derivative", "algebra"],
         "target_skill_id": "derivative", "prerequisite_skill_ids": ["algebra"],
         "learning_objective": "practice", "node_type": "practice", "estimated_minutes": 20,
         "prerequisites": ["learn"], "mastery_target": 70, "source_chunk_ids": ["c1"]},
        {"node_key": "assessment", "order": 3, "skill_ids": ["assessment", "derivative"],
         "target_skill_id": "assessment", "prerequisite_skill_ids": ["derivative"],
         "learning_objective": "assessment", "node_type": "assessment",
         "estimated_minutes": 15, "prerequisites": ["practice"], "mastery_target": 70,
         "source_chunk_ids": ["c1"]},
    ]
    version = repo.create_roadmap_version(session.id, nodes, source="generated")
    repo.activate_roadmap(session.id, version.id, expected_version=0)
    repo.save_mastery_state(session.id, "algebra", MasteryState(35.0, 0.8, 2))
    session_id = session.id
    db.close()

    generated = client.post(f"/api/adaptive-sessions/{session_id}/adaptation-proposals/generate",
                            headers=headers)
    assert generated.status_code == 200, generated.text
    proposal = generated.json()
    op = next(o for o in proposal["operations"] if o["type"] == "add_node")

    applied = client.post(
        f"/api/adaptive-sessions/{session_id}/adaptation-proposals/{proposal['id']}/apply",
        headers=headers, json={"operation_ids": [op["id"]], "expected_version": 1})
    assert applied.status_code == 200, applied.text

    event = metrics.last("adaptation_applied")
    assert event["session_id"] == session_id
    assert event["proposal_id"] == proposal["id"]
    assert event["operation_ids"] == [op["id"]]
    assert event["operation_count"] == 1


# ---- generation_failed ------------------------------------------------------------
def test_generation_failed_metric_on_worker_exception(monkeypatch):
    headers = _auth()
    session_id = _create_session(headers).json()["id"]

    def _boom(user_request, role="student", selected_book=None, selected_grade=None):
        raise RuntimeError("planner exploded")

    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _boom)
    job = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                      headers=headers).json()
    jobs_mod.run_generation_job(job["id"])
    status = client.get(f"/api/generation-jobs/{job['id']}", headers=headers).json()
    assert status["status"] == "failed"

    event = metrics.last("generation_failed")
    assert event["job_id"] == job["id"]
    assert event["session_id"] == session_id
    assert event["kind"] == "roadmap"
    assert event["error_code"] == "GENERATION_FAILED"
    _no_banned_text(event)
