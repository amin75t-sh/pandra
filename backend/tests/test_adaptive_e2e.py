#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Golden-topic end-to-end journeys through the AdaptiveLearning module, one
math and one science topic (fixtures/adaptive_topic_cases.json), each walking
the full pipeline in one continuous flow: session -> diagnostic -> queued
roadmap generation -> queued lesson generation -> three wrong answers ->
remedial stage -> weak-prerequisite adaptation proposal -> partial apply ->
cross-user denial.

RAG retrieval and the lesson/quiz generators are mocked (no network); the
durable queue's worker runs inline (no live Redis/RQ). Scenarios already
covered by dedicated unit tests are referenced, not repeated here:
  - stale `expected_version` on activate -> 409: test_adaptive_roadmap.py
  - a worker crash leaving a job recoverable: test_generation_queue.py
  - partial-selection re-validation on apply: test_adaptation_service.py
  - resume-after-reload semantics: frontend-only (sessionStorage), see
    front/curve/src/utils/storage.ts's diagnostic/generation-key helpers
"""
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth               # noqa: F401
import backend.app.models.adaptive_learning   # noqa: F401
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import CreateSessionRequest
from backend.app.services.mastery_service import MasteryState
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.services import adaptive_roadmap_service as roadmap_mod
from backend.app.services import diagnostic_service as diag_mod
from backend.app.services import adaptive_lesson_service as lesson_mod
from backend.app.workers import adaptive_jobs as jobs_mod

_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "adaptive_topic_cases.json").read_text("utf-8"))
_CASES = _FIXTURE["cases"]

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
_PHONE_SEQ = iter(range(9190000000, 9199999999))


def _auth():
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _fake_retrieve_for(case):
    def _retrieve(self, rag_task, content_types=None, top_k=None):
        return {"retrieval_status": "sufficient", "retrieval_method": "vector(bge-m3)",
                "queries_used": [], "filters_used": {},
                "chunks": [{"chunk_id": "c1", "book": case["book_title"],
                           "chapter": case["chapter_id"], "score": 0.9, "text": "متن درس.",
                           "page_start": case["expected_source"]["page_start"],
                           "page_end": case["expected_source"]["page_end"]}]}
    return _retrieve


def _fake_diagnostic_quiz_for(case):
    def _generate(payload):
        return {"type": "roadmap_item_quiz", "roadmap_item_id": payload["roadmap_item"]["id"],
                "questions": [dict(q, explanation="طبق متن.", difficulty="easy",
                                   source_chunk_ids=["c1"])
                             for q in case["diagnostic_questions"]],
                "context_status": "sufficient", "grounding_status": "fully_grounded",
                "suggested_retrieval_queries": []}
    return _generate


def _fake_structure(user_request, role="student", selected_book=None, selected_grade=None):
    return {"type": "roadmap_structure", "nodes": [
        {"id": "n1", "order": 1, "header": "آموزش مفهوم"},
        {"id": "n2", "order": 2, "header": "تمرین"},
        {"id": "n3", "order": 3, "header": "سنجش"},
    ]}


def _fake_generate_lesson_for(case):
    def _generate(payload):
        source = case["expected_source"]
        return {"type": "textbook_lesson_from_roadmap_item", "roadmap_item_id": "x",
                "title": case["topic_id"], "student_level": "beginner", "short_intro": "مقدمه",
                "lesson_steps": [{"step_number": 1, "header": "تعریف", "explanation": "توضیح",
                                 "source_chunk_ids": ["c1"]}],
                "sources": [{"book": case["book_title"], "chapter": case["chapter_id"],
                            "page_start": source["page_start"], "page_end": source["page_end"],
                            "chunk_id": "c1"}],
                "evidence_map": [{"lesson_step_number": 1, "supported_by_chunk_ids": ["c1"]}],
                "context_status": "sufficient", "grounding_status": "fully_grounded",
                "rag_context_request": None, "suggested_retrieval_queries": []}
    return _generate


def _fake_lesson_quiz(payload):
    return {"type": "roadmap_item_quiz", "roadmap_item_id": "x",
            "questions": [{"question": "چیست؟", "options": ["الف", "ب", "پ", "ت"],
                          "correct_index": 1, "explanation": "e", "difficulty": "easy",
                          "source_chunk_ids": ["c1"]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "suggested_retrieval_queries": []}


@pytest.fixture(autouse=True)
def _reset_db():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _mock_case(monkeypatch, case):
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve_for(case))
    monkeypatch.setattr(diag_mod, "generate_quiz", _fake_diagnostic_quiz_for(case))
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _fake_structure)
    monkeypatch.setattr(lesson_mod, "generate_lesson", _fake_generate_lesson_for(case))
    monkeypatch.setattr(lesson_mod, "generate_quiz", _fake_lesson_quiz)
    monkeypatch.setattr(jobs_mod, "SessionLocal", _TestSession)


def _run_job(headers, job_id):
    jobs_mod.run_generation_job(job_id)
    status = client.get(f"/api/generation-jobs/{job_id}", headers=headers).json()
    assert status["status"] == "succeeded", status


@pytest.mark.parametrize("case", _CASES, ids=[c["id"] for c in _CASES])
def test_golden_topic_full_journey(monkeypatch, case):
    _mock_case(monkeypatch, case)
    headers = _auth()

    # 1. session creation, scoped to the fixture's book/chapter/topic
    # (90 minutes leaves headroom for step 6's remediation node later)
    session_id = client.post("/api/adaptive-sessions", headers=headers, json={
        "book_id": case["book_id"], "chapter_id": case["chapter_id"],
        "topic_id": case["topic_id"], "goal": "learn", "time_budget_minutes": 90,
    }).json()["id"]

    # 2. diagnostic: start -> answer every question correctly -> submit
    started = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                          headers=headers).json()
    answers = [{"question_id": q["id"], "answer": a}
              for q, a in zip(started["questions"], case["diagnostic_answers"])]
    submitted = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/submit",
                            headers=headers, json={"answers": answers})
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "roadmap_generating"

    # 3. roadmap generation is a queued job -> run the worker inline -> preview -> activate
    job = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                      headers=headers).json()
    _run_job(headers, job["id"])
    preview = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview",
                         headers=headers).json()
    node_types = {n["node_type"] for n in preview["nodes"]}
    assert {"learn", "practice", "assessment"} <= node_types
    activated = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/activate",
                            headers=headers,
                            json={"version_id": preview["id"], "expected_version": 0})
    assert activated.status_code == 200, activated.text
    node_id = preview["nodes"][0]["id"]

    # 4. lesson generation is also a queued job -> the resulting question's
    #    sources trace back to this topic's expected page range
    lesson_job = client.post(f"/api/adaptive-sessions/{session_id}/nodes/{node_id}/lesson",
                             headers=headers)
    assert lesson_job.status_code == 202
    _run_job(headers, lesson_job.json()["id"])
    current = client.get(f"/api/adaptive-sessions/{session_id}/lesson/current",
                         headers=headers).json()
    assert current["source_pack"][0]["page_start"] == case["expected_source"]["page_start"]
    question_stage = next(s for s in current["stages"] if s["kind"] == "question")

    # 5. three wrong answers -> hint -> simpler explanation -> a remedial stage
    wrong = {"choice": 0}  # the mocked question's correct_index is 1
    first = client.post(f"/api/adaptive-sessions/{session_id}/stages/{question_stage['id']}/attempts",
                        headers=headers, json={"answer": wrong})
    assert first.json()["next_action"] == "hint"
    second = client.post(f"/api/adaptive-sessions/{session_id}/stages/{question_stage['id']}/attempts",
                         headers=headers, json={"answer": wrong})
    assert second.json()["next_action"] == "simpler_explanation"
    third = client.post(f"/api/adaptive-sessions/{session_id}/stages/{question_stage['id']}/attempts",
                        headers=headers, json={"answer": wrong})
    assert third.json()["next_action"] == "remedial_stage"
    after_remedial = client.get(f"/api/adaptive-sessions/{session_id}/lesson/current",
                                headers=headers).json()
    assert any(s["kind"] == "remedial" for s in after_remedial["stages"])

    # 6. adaptation rule: a weak prerequisite skill proposes remediation
    #    before the node that depends on it (built directly on this session's
    #    active roadmap so the prerequisite skill_id is exactly the fixture's,
    #    rather than the single shared topic skill the auto-generated roadmap
    #    above uses — see test_adaptation_service.py for the rule's own tests)
    db = _TestSession()
    repo = AdaptiveLearningRepository(db)
    session = repo.get_owned_session(session_id, _user_id(db, session_id))
    prereq_skill = case["prerequisite_skill_id"]
    nodes = [
        # a distinct skill_id keeps this node from itself being the trigger
        # for the "prereq_skill is weak" rule below
        {"node_key": "prereq-review", "order": 1, "skill_ids": ["prereq-review-skill"],
         "learning_objective": "مرور پیش‌نیاز", "node_type": "review", "estimated_minutes": 10,
         "prerequisites": [], "mastery_target": 70, "source_chunk_ids": ["c1"]},
        # skill_ids names the prerequisite this node depends on — weak mastery
        # of it is what proposes a remediation node inserted right before it
        {"node_key": "dependent-node", "order": 2, "skill_ids": [prereq_skill],
         "learning_objective": case["topic_id"], "node_type": "learn",
         "estimated_minutes": 20, "prerequisites": ["prereq-review"], "mastery_target": 70,
         "source_chunk_ids": ["c1"]},
        {"node_key": "practice", "order": 3, "skill_ids": [case["topic_id"]],
         "learning_objective": "تمرین", "node_type": "practice", "estimated_minutes": 20,
         "prerequisites": ["dependent-node"], "mastery_target": 70, "source_chunk_ids": ["c1"]},
        {"node_key": "assessment", "order": 4, "skill_ids": [case["topic_id"]],
         "learning_objective": "سنجش", "node_type": "assessment", "estimated_minutes": 15,
         "prerequisites": ["practice"], "mastery_target": 70, "source_chunk_ids": ["c1"]},
    ]
    version = repo.create_roadmap_version(session.id, nodes, source="generated")
    repo.activate_roadmap(session.id, version.id, expected_version=1)
    repo.save_mastery_state(session.id, prereq_skill, MasteryState(30.0, 0.8, 2))
    db.close()

    proposal = client.post(f"/api/adaptive-sessions/{session_id}/adaptation-proposals/generate",
                           headers=headers)
    assert proposal.status_code == 200, proposal.text
    add_ops = [op for op in proposal.json()["operations"] if op["type"] == "add_node"]
    assert add_ops, proposal.json()["operations"]
    assert add_ops[0]["before_node_id"] == "dependent-node"

    # 7. partial apply: accept the remediation
    apply = client.post(
        f"/api/adaptive-sessions/{session_id}/adaptation-proposals/{proposal.json()['id']}/apply",
        headers=headers, json={"operation_ids": [add_ops[0]["id"]], "expected_version": 2})
    assert apply.status_code == 200, apply.text
    assert any(n["node_key"].startswith("remediation-") for n in
              client.get(f"/api/adaptive-sessions/{session_id}/roadmap/active",
                        headers=headers).json()["nodes"])

    # 8. cross-user denial: a stranger gets 404s throughout, never real data
    stranger = _auth()
    for method, path, body in [
        ("get", f"/api/adaptive-sessions/{session_id}", None),
        ("get", f"/api/adaptive-sessions/{session_id}/lesson/current", None),
        ("get", f"/api/adaptive-sessions/{session_id}/roadmap/active", None),
    ]:
        r = client.request(method.upper(), path, headers=stranger, json=body)
        assert r.status_code == 404, (path, r.text)


def _user_id(db, session_id):
    from backend.app.models.adaptive_learning import LearningSession
    return db.get(LearningSession, session_id).user_id


@pytest.mark.parametrize("case", _CASES, ids=[c["id"] for c in _CASES])
def test_golden_topic_without_diagnosis(monkeypatch, case):
    """The manual-level path: skip the diagnostic entirely and go straight to
    roadmap generation — the alternate entry point from Task 9's wizard."""
    _mock_case(monkeypatch, case)
    headers = _auth()
    session_id = client.post("/api/adaptive-sessions", headers=headers, json={
        "book_id": case["book_id"], "chapter_id": case["chapter_id"],
        "topic_id": case["topic_id"], "goal": "learn", "time_budget_minutes": 60,
    }).json()["id"]

    skipped = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/skip",
                          headers=headers, json={"declared_level": "average"})
    assert skipped.status_code == 200
    assert skipped.json()["status"] == "roadmap_generating"

    job = client.post(f"/api/adaptive-sessions/{session_id}/roadmap/generate",
                      headers=headers).json()
    _run_job(headers, job["id"])
    preview = client.get(f"/api/adaptive-sessions/{session_id}/roadmap/preview",
                         headers=headers).json()
    assert preview["status"] == "preview"
