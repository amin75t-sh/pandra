#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API tests for session creation and the optional diagnostic flow. The RAG
retrieval layer and the quiz LLM call are mocked (no network)."""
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
from backend.app.models.adaptive_learning import LearningSession
from backend.app.models.billing import Plan
from backend.app.services import diagnostic_service as diag_mod
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService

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

_PHONE_SEQ = iter(range(9130000000, 9140000000))


def _login() -> str:
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]


def _auth():
    return {"Authorization": f"Bearer {_login()}"}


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
            "queries_used": rag_task.get("retrieval_queries", []),
            "filters_used": rag_task.get("filters", {}),
            "chunks": [{"chunk_id": "c1", "book": "ریاضی ۳", "chapter": "1",
                       "type": "concept", "score": 0.9, "text": "متن مشتق."}]}


def _fake_generate_quiz(payload):
    return {"type": "roadmap_item_quiz", "roadmap_item_id": payload["roadmap_item"]["id"],
            "questions": _QUESTIONS, "context_status": "sufficient",
            "grounding_status": "fully_grounded", "suggested_retrieval_queries": []}


def _fake_structure(user_request, role="student", selected_book=None, selected_grade=None):
    return {"type": "roadmap_structure", "nodes": [
        {"id": "n1", "order": 1, "header": "مفهوم مشتق"},
        {"id": "n2", "order": 2, "header": "قاعده توان"},
        {"id": "n3", "order": 3, "header": "کاربرد مشتق"},
    ]}


@pytest.fixture(autouse=True)
def _mocks(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    # Session creation and the diagnostic routes are check-only gated
    # (adaptive.generate) as of Task 7 — a generous free plan keeps this
    # file's flows unmetered.
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"adaptive.generate": {"daily": 1000, "monthly": 10000}}))
    db.commit()
    db.close()
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    monkeypatch.setattr(diag_mod, "generate_quiz", _fake_generate_quiz)
    monkeypatch.setattr(diag_mod, "plan_roadmap_structure", _fake_structure, raising=False)
    yield


def _create_session(headers, **overrides):
    body = {"book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
           "goal": "learn", "time_budget_minutes": 60}
    body.update(overrides)
    return client.post("/api/adaptive-sessions", headers=headers, json=body)


def test_create_session_starts_as_draft():
    headers = _auth()
    r = _create_session(headers)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "draft"


def test_session_requires_auth():
    r = client.post("/api/adaptive-sessions", json={
        "book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
        "goal": "learn", "time_budget_minutes": 60})
    assert r.status_code == 401


def test_get_session_scoped_to_owner():
    owner, stranger = _auth(), _auth()
    session_id = _create_session(owner).json()["id"]
    assert client.get(f"/api/adaptive-sessions/{session_id}", headers=owner).status_code == 200
    r = client.get(f"/api/adaptive-sessions/{session_id}", headers=stranger)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "SESSION_NOT_FOUND"


def test_list_sessions_returns_only_the_caller_s_own_newest_first():
    owner, stranger = _auth(), _auth()
    first = _create_session(owner).json()["id"]
    second = _create_session(owner, topic_id="integral").json()["id"]
    _create_session(stranger)

    r = client.get("/api/adaptive-sessions", headers=owner)
    assert r.status_code == 200, r.text
    ids = [s["id"] for s in r.json()]
    assert ids == [second, first]


def test_list_sessions_requires_auth():
    assert client.get("/api/adaptive-sessions").status_code == 401


def test_skip_diagnostic_requires_declared_level():
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    missing = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/skip",
                          headers=headers, json={})
    assert missing.status_code == 400
    skipped = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/skip",
                          headers=headers, json={"declared_level": "average"})
    assert skipped.status_code == 200
    assert skipped.json()["status"] == "roadmap_generating"


def test_submit_diagnostic_returns_skill_results():
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    started = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                          headers=headers)
    assert started.status_code == 200, started.text
    body = started.json()
    assert all("correct_answer" not in q for q in body["questions"])
    assert all("correct_index" not in q for q in body["questions"])
    answer_key = {f"q{i + 1}": q["correct_index"] for i, q in enumerate(_QUESTIONS)}
    answers = [{"question_id": q["id"], "answer": answer_key[q["id"]]}
              for q in body["questions"]]
    result = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/submit",
                         headers=headers, json={"answers": answers})
    assert result.status_code == 200, result.text
    payload = result.json()
    assert all("skill_id" in item for item in payload["skills"])
    assert payload["status"] == "roadmap_generating"
    # a perfect answer key should score high confidence-weighted mastery
    assert payload["skills"][0]["score"] > 0


def _session_user_id(session_id: str) -> str:
    db = _TestSession()
    try:
        return db.get(LearningSession, session_id).user_id
    finally:
        db.close()


def _adaptive_generate_usage(user_id: str) -> int:
    from backend.app.repositories.billing_repository import BillingRepository
    from backend.app.services.billing import windows
    db = _TestSession()
    try:
        return BillingRepository(db).used(user_id, "adaptive.generate",
                                          windows.tehran_today())[0]
    finally:
        db.close()


def test_diagnostic_start_twice_returns_the_same_attempt_and_generates_once(monkeypatch):
    """`diagnostic/start` calls generate_quiz (a real RAG+LLM call) on every
    invocation unless guarded. Without an idempotency guard, a caller could
    loop this one endpoint for unbounded free generation. Calling it twice
    must generate once and hand back the same pending attempt the second
    time -- independent of the billing question below (billing_gate.py
    charges `start` itself now; see the two tests after this one)."""
    calls = {"n": 0}

    def _counting_generate_quiz(payload):
        calls["n"] += 1
        return _fake_generate_quiz(payload)

    monkeypatch.setattr(diag_mod, "generate_quiz", _counting_generate_quiz)

    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    first = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                        headers=headers)
    second = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                         headers=headers)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["id"] == second.json()["id"]
    assert calls["n"] == 1


def test_diagnostic_start_charges_once_then_nothing_on_the_short_circuit():
    """`diagnostic/start` was promoted from CheckOnly to a chargeable route
    (see the ROUTE_GATING comment in billing_gate.py): starting a session is
    NOT a bounded sequence by itself -- create_session and submit are both
    cheap/CheckOnly, so leaving start uncharged let `create -> start` loop
    for free generation. The first call must charge exactly one
    adaptive.generate unit; a second call right after it must charge
    nothing, because DiagnosticService.start's idempotency guard hands back
    the same pending attempt instead of regenerating."""
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    user_id = _session_user_id(session_id)
    assert _adaptive_generate_usage(user_id) == 0

    first = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                        headers=headers)
    assert first.status_code == 200, first.text
    assert _adaptive_generate_usage(user_id) == 1

    second = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                         headers=headers)
    assert second.status_code == 200, second.text
    assert _adaptive_generate_usage(user_id) == 1, \
        "re-opening a pending attempt must not charge again"


def test_a_submit_then_start_cycle_charges_again_because_it_regenerates():
    """`submit()` terminalizes the pending attempt (status="submitted") and
    accepts an empty answer list, so `submit -> start -> submit -> start …`
    is a real regeneration loop, not a re-open of the same attempt -- the
    idempotency guard only short-circuits while the latest attempt is still
    unsubmitted. Each `start()` called after a `submit()` must charge again."""
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    user_id = _session_user_id(session_id)

    first = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                        headers=headers)
    assert first.status_code == 200, first.text
    assert _adaptive_generate_usage(user_id) == 1

    submitted = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/submit",
                            headers=headers, json={"answers": []})
    assert submitted.status_code == 200, submitted.text

    second = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                         headers=headers)
    assert second.status_code == 200, second.text
    assert _adaptive_generate_usage(user_id) == 2, \
        "a diagnostic re-opened after submit must regenerate and be charged again"


def test_diagnostic_questions_are_distributed_across_blueprint_skills():
    headers = _auth()
    session_id = _create_session(headers).json()["id"]

    started = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                          headers=headers)

    assert started.status_code == 200, started.text
    skill_ids = [question["skill_id"] for question in started.json()["questions"]]
    assert len(set(skill_ids)) >= 2


def test_diagnostic_blueprint_respects_thirty_minute_base_budget(monkeypatch):
    monkeypatch.setattr(diag_mod, "plan_roadmap_structure", lambda *args, **kwargs: {
        "type": "roadmap_structure",
        "nodes": [
            {"id": f"n{index}", "order": index, "header": f"گام {index}"}
            for index in range(1, 7)
        ],
    })
    headers = _auth()
    session_id = _create_session(headers, time_budget_minutes=30).json()["id"]

    started = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                          headers=headers)

    assert started.status_code == 200, started.text
    with _TestSession() as db:
        session = db.get(LearningSession, session_id)
        assert len(session.skill_blueprint) == 3


def _find_leaked_keys(value, banned, path=""):
    """Recursively scan a JSON-decoded body for any of `banned` key names."""
    hits = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k in banned:
                hits.append(f"{path}.{k}")
            hits.extend(_find_leaked_keys(v, banned, f"{path}.{k}"))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            hits.extend(_find_leaked_keys(v, banned, f"{path}[{i}]"))
    return hits


def test_diagnostic_start_never_leaks_answer_key():
    headers = _auth()
    session_id = _create_session(headers).json()["id"]
    started = client.post(f"/api/adaptive-sessions/{session_id}/diagnostic/start",
                          headers=headers)
    leaked = _find_leaked_keys(started.json(), {"correct_index", "correct_answer"})
    assert leaked == [], f"answer key leaked at: {leaked}"


def test_diagnostic_ownership_enforced():
    owner, stranger = _auth(), _auth()
    session_id = _create_session(owner).json()["id"]
    paths = [
        ("post", f"/api/adaptive-sessions/{session_id}/diagnostic/start", None),
        ("post", f"/api/adaptive-sessions/{session_id}/diagnostic/submit", {"answers": []}),
        ("post", f"/api/adaptive-sessions/{session_id}/diagnostic/skip",
         {"declared_level": "average"}),
    ]
    for method, path, body in paths:
        response = client.request(method.upper(), path, headers=stranger, json=body)
        assert response.status_code == 404, (path, response.text)
        assert response.json()["error"]["code"] == "SESSION_NOT_FOUND"
