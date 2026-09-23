#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Source-pack grounding, structured grading, and the resumable stage API.
RAG retrieval and the lesson/quiz generators are mocked (no network)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth               # noqa: F401
import backend.app.models.adaptive_learning   # noqa: F401
import backend.app.models.billing             # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import Plan
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import CreateSessionRequest
from backend.app.services.adaptive_lesson_service import AdaptiveLessonService, UngroundedLesson
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.services import adaptive_lesson_service as lesson_mod
from backend.app.workers import adaptive_jobs as jobs_mod

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    # nodes/{id}/lesson is charge-gated (adaptive.generate) as of Task 7 —
    # a generous free plan keeps this file's API flow unmetered.
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"adaptive.generate": {"daily": 1000, "monthly": 10000}}))
    db.commit()
    db.close()
    yield


@pytest.fixture
def db():
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db):
    u = User(phone="+989170000000")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def repo(db):
    return AdaptiveLearningRepository(db)


@pytest.fixture
def session(repo, user):
    return repo.create_session(user.id, CreateSessionRequest(
        book_id="math-12", chapter_id="c5", topic_id="derivative",
        goal="learn", time_budget_minutes=60))


@pytest.fixture
def node(repo, session):
    version = repo.create_roadmap_version(session.id, nodes=[{
        "node_key": "learn", "order": 1, "skill_ids": ["derivative"],
        "learning_objective": "فهم مشتق", "node_type": "learn",
        "estimated_minutes": 20, "prerequisites": [], "mastery_target": 70,
        "source_chunk_ids": ["c1"],
    }], source="generated")
    return repo.get_nodes(version.id)[0]


@pytest.fixture
def service(repo):
    return AdaptiveLessonService(repo)


@pytest.fixture
def lesson_version(repo, session, node):
    return repo.create_lesson_version(session.id, node.id,
                                      source_pack=[{"chunk_id": "c1", "book": "ریاضی ۳"}])


def test_rejects_stage_with_unknown_source_chunk(service, lesson_version):
    with pytest.raises(UngroundedLesson):
        service.save_stage(lesson_version, {
            "kind": "explanation", "content": {"header": "x", "explanation": "y"},
            "source_chunk_ids": ["outside-pack"],
        }, order=1)


def test_accepts_stage_whose_sources_are_in_the_pack(service, repo, lesson_version):
    stage = service.save_stage(lesson_version, {
        "kind": "explanation", "content": {"header": "x", "explanation": "y"},
        "source_chunk_ids": ["c1"],
    }, order=1)
    assert stage.source_chunk_ids == ["c1"]
    assert repo.get_stages(lesson_version.id) == [stage]


@pytest.fixture
def question_stage(repo, lesson_version):
    return repo.add_lesson_stage(lesson_version.id, order=1, kind="question",
                                 content={"prompt": "?", "options": ["a", "b"],
                                         "correct_index": 0, "type": "multiple_choice"},
                                 source_chunk_ids=["c1"])


def test_correct_answer_continues_and_records_evidence(service, node, question_stage, user):
    response = service.submit_attempt(question_stage, node, user.id, {"choice": 0})
    assert response.is_correct is True
    assert response.next_action == "continue"
    assert response.mastery_evidence.kind == "micro_check"
    assert response.mastery_evidence.result_percent == 100.0


def test_first_and_second_wrong_attempts_give_hints_without_evidence(service, node,
                                                                      question_stage, user):
    first = service.submit_attempt(question_stage, node, user.id, {"choice": 1})
    assert first.next_action == "hint"
    assert first.mastery_evidence is None
    second = service.submit_attempt(question_stage, node, user.id, {"choice": 1})
    assert second.next_action == "simpler_explanation"
    assert second.mastery_evidence is None


def test_third_wrong_attempt_creates_remedial_stage(service, repo, node, question_stage, user):
    response = None
    for _ in range(3):
        response = service.submit_attempt(question_stage, node, user.id, {"choice": 1})
    assert response.next_action == "remedial_stage"
    assert response.mastery_evidence.kind == "micro_check"
    assert response.mastery_evidence.result_percent == 0.0
    stages = repo.get_stages(question_stage.lesson_version_id)
    assert any(s.kind == "remedial" for s in stages)
    assert [s.kind for s in stages[-2:]] == ["remedial", "question"]
    assert question_stage.status == "completed"


# ---- API flow -------------------------------------------------------------
def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)
_PHONE_SEQ = iter(range(9160000000, 9170000000))


def _auth():
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _fake_retrieve(self, rag_task, content_types=None, top_k=None):
    return {"retrieval_status": "sufficient", "retrieval_method": "vector(bge-m3)",
            "queries_used": [], "filters_used": {},
            "chunks": [{"chunk_id": "c1", "book": "ریاضی ۳", "chapter": "1", "score": 0.9,
                       "text": "متن مشتق.", "page_start": 10, "page_end": 10}]}


def _fake_generate_lesson(payload):
    return {"type": "textbook_lesson_from_roadmap_item", "roadmap_item_id": "x",
            "title": "مشتق", "student_level": "beginner", "short_intro": "مقدمه",
            "lesson_steps": [{"step_number": 1, "header": "تعریف", "explanation": "توضیح",
                             "source_chunk_ids": ["c1"]}],
            "sources": [{"book": "ریاضی ۳", "chapter": "1", "page_start": 10, "page_end": 10,
                        "chunk_id": "c1"}],
            "evidence_map": [{"lesson_step_number": 1, "supported_by_chunk_ids": ["c1"]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "rag_context_request": None, "suggested_retrieval_queries": []}


def _fake_generate_quiz(payload):
    return {"type": "roadmap_item_quiz", "roadmap_item_id": "x",
            "questions": [{"question": "چیست؟", "options": ["الف", "ب", "پ", "ت"],
                          "correct_index": 1, "explanation": "e", "difficulty": "easy",
                          "source_chunk_ids": ["c1"]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "suggested_retrieval_queries": []}


@pytest.fixture(autouse=True)
def _api_mocks(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    monkeypatch.setattr(lesson_mod, "generate_lesson", _fake_generate_lesson)
    monkeypatch.setattr(lesson_mod, "generate_quiz", _fake_generate_quiz)
    # roadmap/generate and node lesson generation both go through the
    # durable queue now — run the worker inline (no live Redis/RQ) against
    # the same in-memory test engine.
    monkeypatch.setattr(jobs_mod, "SessionLocal", _TestSession)
    yield


def _run_job(headers, job_id):
    jobs_mod.run_generation_job(job_id)
    status = client.get(f"/api/generation-jobs/{job_id}", headers=headers).json()
    assert status["status"] == "succeeded", status
    return status


def _create_session_and_node(headers):
    from backend.app.services import adaptive_roadmap_service as roadmap_mod

    def fake_structure(user_request, role="student", selected_book=None, selected_grade=None):
        return {"type": "roadmap_structure", "nodes": [
            {"id": "n1", "order": 1, "header": "آموزش مفهوم"},
            {"id": "n2", "order": 2, "header": "تمرین"},
            {"id": "n3", "order": 3, "header": "سنجش"},
        ]}
    import unittest.mock as mock
    with mock.patch.object(roadmap_mod, "plan_roadmap_structure", fake_structure):
        session_id = client.post("/api/adaptive-sessions", headers=headers, json={
            "book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
            "goal": "learn", "time_budget_minutes": 60}).json()["id"]
        job = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                          headers=headers).json()
        _run_job(headers, job["id"])
        generated = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview",
                               headers=headers).json()
        client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate", headers=headers,
                   json={"version_id": generated["id"], "expected_version": 0})
    node_id = generated["nodes"][0]["id"]
    return session_id, node_id


def _generate_lesson(headers, session_id, node_id):
    job = client.post(f"/api/adaptive-sessions/{session_id}/nodes/{node_id}/lesson",
                      headers=headers)
    assert job.status_code == 202, job.text
    _run_job(headers, job.json()["id"])
    return client.get(f"/api/adaptive-sessions/{session_id}/lesson/current",
                      headers=headers).json()


def test_generate_lesson_never_leaks_correct_index():
    headers = _auth()
    session_id, node_id = _create_session_and_node(headers)
    body = _generate_lesson(headers, session_id, node_id)
    assert body["status"] == "ready"
    for stage in body["stages"]:
        assert "correct_index" not in stage["content"]


def test_get_current_lesson_and_submit_attempt_flow():
    headers = _auth()
    session_id, node_id = _create_session_and_node(headers)
    current = _generate_lesson(headers, session_id, node_id)

    question_stages = [s for s in current["stages"] if s["kind"] == "question"]
    assert question_stages, "fixture lesson must contain a question stage"
    stage_id = question_stages[0]["id"]

    correct = client.post(f"/api/adaptive-sessions/{session_id}/stages/{stage_id}/attempts",
                          headers=headers, json={"answer": {"choice": 1}})
    assert correct.status_code == 200, correct.text
    assert correct.json()["is_correct"] is True
    assert correct.json()["next_action"] == "continue"


def test_question_stage_cannot_be_completed_without_grading():
    headers = _auth()
    session_id, node_id = _create_session_and_node(headers)
    lesson = _generate_lesson(headers, session_id, node_id)
    question = next(stage for stage in lesson["stages"] if stage["kind"] == "question")

    response = client.post(
        f"/api/adaptive-sessions/{session_id}/stages/{question['id']}/complete",
        headers=headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "QUESTION_REQUIRES_ANSWER"


def _complete_lesson_stages(headers, session_id, lesson):
    transition = None
    for stage in lesson["stages"]:
        if stage["kind"] == "question":
            response = client.post(
                f"/api/adaptive-sessions/{session_id}/stages/{stage['id']}/attempts",
                headers=headers, json={"answer": {"choice": 1}})
        else:
            response = client.post(
                f"/api/adaptive-sessions/{session_id}/stages/{stage['id']}/complete",
                headers=headers)
        assert response.status_code == 200, response.text
        transition = response.json()
    return transition


def test_server_completion_advances_all_nodes_and_finishes_session():
    headers = _auth()
    session_id, first_node_id = _create_session_and_node(headers)
    active = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/active",
                        headers=headers).json()
    ordered_nodes = sorted(active["nodes"], key=lambda item: item["order"])

    for index, node in enumerate(ordered_nodes):
        lesson = _generate_lesson(headers, session_id, node["id"])
        transition = _complete_lesson_stages(headers, session_id, lesson)
        assert transition["node_status"] == "completed"
        if index + 1 < len(ordered_nodes):
            assert transition["next_node_id"] == ordered_nodes[index + 1]["id"]
            assert transition["session_status"] == "active"
        else:
            assert transition["next_node_id"] is None
            assert transition["session_status"] == "adaptation_review"

    refreshed = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/active",
                           headers=headers).json()
    assert [node["status"] for node in refreshed["nodes"]] == [
        "completed", "completed", "completed"]

    repeated = client.post(
        f"/api/adaptive-sessions/{session_id}/stages/{lesson['stages'][-1]['id']}/complete",
        headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["session_status"] == "adaptation_review"

    finished = client.get(f"/api/adaptive-sessions/{session_id}/lesson/current",
                          headers=headers)
    assert finished.status_code == 409
    assert finished.json()["error"]["code"] == "LEARNING_PATH_FINISHED"


def test_lesson_generate_enqueues_a_job():
    headers = _auth()
    session_id, node_id = _create_session_and_node(headers)
    r = client.post(f"/api/adaptive-sessions/{session_id}/nodes/{node_id}/lesson",
                    headers=headers)
    assert r.status_code == 202
    assert r.json()["status"] == "queued"
    assert r.json()["kind"] == "lesson_stage"


def test_locked_node_cannot_generate_lesson_before_previous_node_completes():
    headers = _auth()
    session_id, _ = _create_session_and_node(headers)
    active = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/active",
                        headers=headers).json()
    second_node = sorted(active["nodes"], key=lambda item: item["order"])[1]

    response = client.post(
        f"/api/adaptive-sessions/{session_id}/nodes/{second_node['id']}/lesson",
        headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ROADMAP_NODE_LOCKED"


def test_current_lesson_exposes_source_pack_and_stage_citations():
    headers = _auth()
    session_id, node_id = _create_session_and_node(headers)
    body = _generate_lesson(headers, session_id, node_id)
    assert body["source_pack"], "expected the immutable source pack to be exposed"
    assert body["source_pack"][0]["chunk_id"] == "c1"
    explanation_stages = [s for s in body["stages"] if s["kind"] == "explanation"]
    assert explanation_stages and explanation_stages[0]["source_chunk_ids"] == ["c1"]


def test_lesson_endpoints_ownership_enforced():
    owner, stranger = _auth(), _auth()
    session_id, node_id = _create_session_and_node(owner)
    r = client.post(f"/api/adaptive-sessions/{session_id}/nodes/{node_id}/lesson",
                    headers=stranger)
    assert r.status_code == 404
    r = client.get(f"/api/adaptive-sessions/{session_id}/lesson/current", headers=stranger)
    assert r.status_code == 404
