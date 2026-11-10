#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roadmap Module API tests. LLM and RAG layers are mocked (no network)."""
import json
import pytest
from urllib.error import URLError
import ai.rag.roadmap_planner as roadmap_planner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.roadmaps  # noqa: F401  register models
import backend.app.models.billing  # noqa: F401  register plans/subscriptions
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.services import roadmap_planner_service as planner_mod
from backend.app.services import roadmap_lesson_service as lesson_mod
from backend.app.services import quiz_service as quiz_mod
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
# route module imports plan_roadmap_stream directly -> patch it there
from backend.app.api.routes import roadmaps as roadmap_routes

# ---- in-memory DB shared across connections --------------------------------
_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

# A generous free plan, seeded once: this module's DB is NOT reset between
# tests (see the _mocks note below), and this module tests roadmap generation
# behavior, not billing caps, so every gated route needs a plan that never
# actually locks.
with _TestSession() as _db:
    _db.add(Plan(key="free", title_fa="رایگان", is_free=True,
                limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    _db.commit()

def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = _override_db
client = TestClient(app)

# ---- auth (node/lesson/quiz/detail endpoints are owner-scoped) -------------
# This module's DB is NOT reset between tests (see _mocks below), so a fixed
# phone number would exhaust the request-otp rate limit partway through the
# file. Each call gets its own phone instead.
_AUTH = {}
_PHONE_SEQ = iter(range(9120000000, 9130000000))

def _login() -> str:
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]

def _h():
    if "headers" not in _AUTH:
        _AUTH["headers"] = {"Authorization": f"Bearer {_login()}"}
    return _AUTH["headers"]

# ---- fakes -----------------------------------------------------------------
CALLS = {"planner": 0, "lesson": 0, "retrieve": 0, "quiz": 0}

def fake_roadmap(user_request, role="student", selected_book=None, selected_grade=None):
    CALLS["planner"] += 1
    def node(i, header):
        return {"id": f"n{i}", "order": i, "header": header,
                "description": f"توضیح {header}", "learning_goal": f"هدف {header}",
                "prerequisites": [] if i == 1 else [f"n{i-1}"],
                "estimated_difficulty": "easy", "content_types_to_retrieve": ["concept"],
                "rag_task": {"action": "explain_step_by_step",
                             "retrieval_query": f"{header} شیمی",
                             "retrieval_queries": [header, f"تعریف {header}"],
                             "filters": {"subject": "شیمی", "book": selected_book,
                                         "grade": selected_grade, "chapter": "1",
                                         "lesson": None, "topic": header},
                             "instruction_for_click": "ساده توضیح بده"},
                "completion_check": f"بتوانم {header} را توضیح دهم"}
    return {"type": "learning_roadmap", "user_request": user_request,
            "detected_subject": "شیمی", "detected_book": selected_book,
            "detected_grade": selected_grade,
            "detected_scope": {"chapter": "1", "lesson": None, "topic": "اسید و باز"},
            "roadmap_title": "مسیر یادگیری اسید و باز", "roadmap_summary": "خلاصه",
            "level": "beginner",
            "nodes": [node(1, "اسید چیست"), node(2, "باز چیست"),
                      node(3, "واکنش خنثی‌سازی"), node(4, "تمرین")],
            "next_action_label": "شروع"}

def fake_retrieve_sufficient(self, rag_task, content_types=None, top_k=None):
    CALLS["retrieve"] += 1
    return {"retrieval_status": "sufficient",
            "retrieval_method": "vector(bge-m3)+rerank(bge-reranker)",
            "queries_used": rag_task.get("retrieval_queries", []),
            "filters_used": rag_task.get("filters", {}),
            "chunks": [
                {"chunk_id": "c1", "book": "شیمی ۳", "chapter": "1",
                 "section_title": "اسید", "page_start": 13, "page_end": 13,
                 "type": "concept", "score": 0.9, "text": "اسید ماده‌ای ترش‌مزه است."},
                {"chunk_id": "c2", "book": "شیمی ۳", "chapter": "1",
                 "section_title": "باز", "page_start": 14, "page_end": 14,
                 "type": "concept", "score": 0.7, "text": "باز ماده‌ای تلخ‌مزه است."}]}

def fake_retrieve_empty(self, rag_task, content_types=None, top_k=None):
    CALLS["retrieve"] += 1
    return {"retrieval_status": "insufficient", "retrieval_method": "vector(bge-m3)",
            "queries_used": rag_task.get("retrieval_queries", []),
            "filters_used": rag_task.get("filters", {}), "chunks": []}

def fake_generate_lesson(payload):
    CALLS["lesson"] += 1
    rag = payload["rag_context"]
    item_id = payload["roadmap_item"]["id"]
    if not rag["chunks"]:
        return {"type": "textbook_lesson_from_roadmap_item", "roadmap_item_id": item_id,
                "title": "", "student_level": "beginner", "short_intro": "",
                "lesson_steps": [], "sources": [], "evidence_map": [],
                "context_status": "insufficient", "grounding_status": "not_enough_rag_context",
                "rag_context_request": {"reason": "no_chunks"},
                "suggested_retrieval_queries": ["اسید چیست"]}
    first = rag["chunks"][0]
    # NOTE: deliberately also cite a HALLUCINATED id to test backend sanitization
    return {"type": "textbook_lesson_from_roadmap_item", "roadmap_item_id": item_id,
            "title": "اسید چیست", "student_level": "beginner",
            "short_intro": "در این درس اسید را می‌آموزی.",
            "lesson_steps": [{"step_number": 1, "header": "تعریف اسید",
                              "explanation": "اسید ترش‌مزه است.",
                              "source_chunk_ids": [first["chunk_id"], "HALLUCINATED"]}],
            "sources": [{"book": "شیمی ۳", "chapter": "1", "section_title": "اسید",
                         "page_start": 13, "page_end": 13, "chunk_id": first["chunk_id"]},
                        {"book": "x", "chapter": "9", "page_start": 999,
                         "chunk_id": "HALLUCINATED"}],
            "evidence_map": [{"lesson_step_number": 1,
                              "supported_by_chunk_ids": [first["chunk_id"], "HALLUCINATED"]}],
            "next_action": {"label": "بعدی", "next_roadmap_item_id": None},
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "rag_context_request": None, "suggested_retrieval_queries": []}

def fake_generate_quiz(payload):
    CALLS["quiz"] += 1
    rag = payload["rag_context"]
    item_id = payload["roadmap_item"]["id"]
    if not rag["chunks"]:
        return {"type": "roadmap_item_quiz", "roadmap_item_id": item_id, "questions": [],
                "context_status": "insufficient", "grounding_status": "not_enough_rag_context",
                "suggested_retrieval_queries": ["اسید چیست"]}
    first = rag["chunks"][0]["chunk_id"]
    # deliberately cite a HALLUCINATED id to prove backend sanitization drops it
    return {"type": "roadmap_item_quiz", "roadmap_item_id": item_id,
            "questions": [
                {"question": "اسید چه مزه‌ای دارد؟", "options": ["ترش", "تلخ", "شور", "بی‌مزه"],
                 "correct_index": 0, "explanation": "طبق متن اسید ترش‌مزه است.",
                 "difficulty": "easy", "source_chunk_ids": [first]},
                {"question": "سؤال بی‌استناد", "options": ["الف", "ب", "پ", "ت"],
                 "correct_index": 1, "explanation": "", "difficulty": "easy",
                 "source_chunk_ids": ["HALLUCINATED"]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "suggested_retrieval_queries": []}

@pytest.fixture(autouse=True)
def _mocks(monkeypatch):
    # Re-bind get_db to this module's engine (other API test modules override it
    # too; last import wins) so the full suite stays isolated when run together.
    app.dependency_overrides[get_db] = _override_db
    _AUTH.clear()  # force a fresh login (own phone/token) per test
    CALLS.update(planner=0, lesson=0, retrieve=0, quiz=0)
    monkeypatch.setattr(roadmap_routes.settings, "ROADMAP_EVIDENCE_FIRST_ENABLED", False)
    # This module calls /generate, /generate/stream and /generate/structure
    # with no Authorization header throughout (the legacy/dev flow this file
    # was written to test). That path is now a flag-gated escape hatch, off
    # by default in production — flip it on here so this file documents
    # anonymous generation as an explicit dev affordance.
    monkeypatch.setattr(roadmap_routes.settings, "ROADMAP_ALLOW_ANONYMOUS_GENERATION", True)
    monkeypatch.setattr(planner_mod, "plan_roadmap", fake_roadmap)
    monkeypatch.setattr(lesson_mod, "generate_lesson", fake_generate_lesson)
    monkeypatch.setattr(quiz_mod, "generate_quiz", fake_generate_quiz)
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", fake_retrieve_sufficient)
    yield

def _make_roadmap():
    r = client.post("/api/roadmaps/generate", headers=_h(), json={
        "user_request": "فصل اسید و باز رو از صفر یادم بده", "role": "student",
        "selected_book": "شیمی ۳", "selected_grade": "12", "session_id": "s1"})
    assert r.status_code == 200, r.text
    return r.json()

# ---- tests -----------------------------------------------------------------
def test_generate_request_validation():
    r = client.post("/api/roadmaps/generate", json={"role": "student"})  # no user_request
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_REQUEST"

def test_generate_and_persist_roadmap():
    rm = _make_roadmap()
    assert rm["type"] == "learning_roadmap"
    assert len(rm["nodes"]) == 4
    assert rm["nodes"][0]["header"] == "اسید چیست"          # Persian preserved
    assert all(n["rag_task"]["retrieval_queries"] for n in rm["nodes"])

def test_get_roadmap_returns_nodes_in_order():
    rid = _make_roadmap()["roadmap_id"]
    r = client.get(f"/api/roadmaps/{rid}")
    assert r.status_code == 200
    orders = [n["order"] for n in r.json()["nodes"]]
    assert orders == sorted(orders)

def test_generate_lesson_runs_rag_and_llm_and_saves():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    r = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson",
                    headers=_h(), json={"regenerate": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert CALLS["retrieve"] == 1 and CALLS["lesson"] == 1
    assert body["context_status"] == "sufficient"
    assert body["grounding_status"] == "fully_grounded"
    assert "lesson_id" in body

def test_sources_cannot_cite_unknown_chunks():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    body = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson",
                       headers=_h(), json={"regenerate": False}).json()
    src_ids = {s["chunk_id"] for s in body["sources"]}
    assert "HALLUCINATED" not in src_ids                    # backend stripped it
    assert src_ids == {"c1"}
    step_ids = body["lesson_steps"][0]["source_chunk_ids"]
    assert "HALLUCINATED" not in step_ids
    ev_ids = body["evidence_map"][0]["supported_by_chunk_ids"]
    assert "HALLUCINATED" not in ev_ids

def test_lesson_cache_hit_skips_llm():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", headers=_h(),
               json={"regenerate": False})
    n_lesson_after_first = CALLS["lesson"]
    # second call with regenerate=false must NOT call the LLM again
    r2 = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", headers=_h(),
                     json={"regenerate": False})
    assert r2.status_code == 200
    assert CALLS["lesson"] == n_lesson_after_first

def test_regenerate_calls_llm_again():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", headers=_h(),
               json={"regenerate": False})
    before = CALLS["lesson"]
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", headers=_h(),
               json={"regenerate": True})
    assert CALLS["lesson"] == before + 1

def test_insufficient_context(monkeypatch):
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", fake_retrieve_empty)
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    body = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson",
                       headers=_h(), json={"regenerate": True}).json()
    assert body["context_status"] == "insufficient"
    assert body["grounding_status"] == "not_enough_rag_context"
    assert body["lesson_steps"] == []
    assert body["rag_context_request"] is not None

def test_filters_passed_to_rag_layer():
    captured = {}
    def capture(self, rag_task, content_types=None, top_k=None):
        captured["filters"] = rag_task.get("filters")
        return fake_retrieve_sufficient(self, rag_task, content_types, top_k)
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    import backend.app.services.roadmap_rag_context_service as m
    orig = m.RoadmapRagContextService.retrieve
    m.RoadmapRagContextService.retrieve = capture
    try:
        client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", headers=_h(),
                   json={"regenerate": True})
    finally:
        m.RoadmapRagContextService.retrieve = orig
    assert captured["filters"]["chapter"] == "1"
    assert captured["filters"]["subject"] == "شیمی"

def test_404_missing_roadmap():
    r = client.get("/api/roadmaps/does-not-exist")
    assert r.status_code == 404 and r.json()["error"]["code"] == "ROADMAP_NOT_FOUND"

def test_404_missing_node():
    rid = _make_roadmap()["roadmap_id"]
    r = client.post(f"/api/roadmaps/{rid}/items/nope/lesson", headers=_h(),
                    json={"regenerate": True})
    assert r.status_code == 404 and r.json()["error"]["code"] == "ROADMAP_NODE_NOT_FOUND"

def test_502_invalid_llm_output(monkeypatch):
    def boom(*a, **k):
        raise ValueError("planner_failed: could_not_generate_roadmap")
    monkeypatch.setattr(planner_mod, "plan_roadmap", boom)
    r = client.post("/api/roadmaps/generate", json={"user_request": "x", "role": "student"})
    assert r.status_code == 502 and r.json()["error"]["code"] == "LLM_PROVIDER_ERROR"

def test_get_lesson_404_when_missing():
    rm = _make_roadmap()
    nid = rm["nodes"][1]["id"]
    r = client.get(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", headers=_h())
    assert r.status_code == 404 and r.json()["error"]["code"] == "LESSON_NOT_FOUND"


# ---- streaming roadmap ------------------------------------------------------
def fake_roadmap_stream(user_request, role="student", selected_book=None,
                        selected_grade=None):
    """Mimic plan_roadmap_stream: yield header -> nodes -> done events."""
    full = fake_roadmap(user_request, role, selected_book, selected_grade)
    yield {"event": "header", "roadmap_title": full["roadmap_title"],
           "level": full["level"], "detected_subject": full["detected_subject"]}
    for i, n in enumerate(full["nodes"], 1):
        yield {"event": "node", "order": i, "node": n}
    yield {"event": "done", "total": len(full["nodes"]), "final": full}


def test_stream_emits_header_nodes_done_and_persists(monkeypatch):
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_stream", fake_roadmap_stream)
    with client.stream("POST", "/api/roadmaps/generate/stream",
                       json={"user_request": "فصل اسید و باز", "role": "student",
                             "selected_book": "شیمی ۳", "selected_grade": "12",
                             "session_id": "s1"}) as r:
        assert r.status_code == 200
        events = _parse_sse_stream(r)
    # sequence: one header, four nodes, one done
    assert [e[0] for e in events] == ["header", "node", "node", "node", "node", "done"]
    header = events[0][1]
    assert header["roadmap_title"] == "مسیر یادگیری اسید و باز"
    nodes = [payload for et, payload in events if et == "node"]
    assert [n["order"] for n in nodes] == [1, 2, 3, 4]
    assert nodes[0]["node"]["header"] == "اسید چیست"            # Persian preserved
    done = events[-1][1]
    assert done["total"] == 4
    rid = done["roadmap_id"]
    assert rid
    # persisted: GET /roadmaps/{id} returns the full roadmap
    got = client.get(f"/api/roadmaps/{rid}").json()
    assert len(got["nodes"]) == 4
    assert got["nodes"][0]["header"] == "اسید چیست"


def test_stream_surfaces_error_event(monkeypatch):
    """PRD I-06: the failure reaches the client as a code and a fixed Persian
    message; the exception text (hostnames, keys, stack detail) only reaches the log."""
    def broken(*a, **k):
        if False:  # make it a generator so it's treated as one
            yield {}
        raise RuntimeError("boom sk-live-9f3 at gpu-node-7.internal")
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_stream", broken)
    with client.stream("POST", "/api/roadmaps/generate/stream",
                       json={"user_request": "x", "role": "student"}) as r:
        assert r.status_code == 200          # SSE always 200; error is an event
        events = _parse_sse_stream(r)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "INTERNAL"
    assert "boom" not in events[-1][1]["message"]
    assert "sk-live" not in events[-1][1]["message"]


@pytest.mark.parametrize("exc, code", [
    (URLError("gpu-node-7.internal refused"), "PROVIDER_UNREACHABLE"),
])
def test_stream_provider_errors_carry_a_code_not_the_exception(monkeypatch, exc, code):
    def broken(*a, **k):
        if False:
            yield {}
        raise exc
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_stream", broken)
    with client.stream("POST", "/api/roadmaps/generate/stream",
                       json={"user_request": "x", "role": "student"}) as r:
        events = _parse_sse_stream(r)
    assert events[-1][1]["code"] == code
    assert "gpu-node-7" not in events[-1][1]["message"]


def test_a_planner_error_event_is_not_forwarded_raw(monkeypatch):
    """plan_roadmap_stream reports its own failures as `error` events; the route
    must not pass their text through either."""
    def failing(*a, **k):
        yield {"event": "error", "code": "PLANNER_FAILED",
               "message": "ValueError: sk-live-9f3 at gpu-node-7.internal"}
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_stream", failing)
    with client.stream("POST", "/api/roadmaps/generate/stream",
                       json={"user_request": "x", "role": "student"}) as r:
        events = _parse_sse_stream(r)
    assert events[-1][1]["code"] == "PLANNER_FAILED"
    assert "gpu-node-7" not in events[-1][1]["message"]


def _parse_sse_stream(response):
    """Collect (event, payload) pairs from a streaming SSE response.

    Robust to iter_lines() collapsing blank separators: flush the current event
    when a new 'event:' line starts, rather than relying on blank lines."""
    events = []
    event = None
    data_lines = []

    def flush():
        nonlocal event, data_lines
        if event is not None:
            payload = json.loads("".join(data_lines)) if data_lines else {}
            events.append((event, payload))
            event, data_lines = None, []

    for line in response.iter_lines():
        if isinstance(line, bytes):
            line = line.decode("utf-8")
        if line.startswith("event: "):
            flush()                                   # previous event is done
            event = line[len("event: "):].strip()
        elif line.startswith("data: "):
            data_lines.append(line[len("data: "):])
        # blank lines are ignored — a new 'event:' is the real separator
    flush()                                           # trailing event
    return events


# ---- two-phase: structure + per-node detail ---------------------------------
def fake_structure(user_request, role="student", selected_book=None,
                   selected_grade=None):
    """Mimic plan_roadmap_structure: lean nodes, no rag_task, pending detail."""
    def n(i, header, chapter):
        return {"order": i, "id": f"n{i}", "header": header,
                "estimated_difficulty": "easy" if i == 1 else "medium",
                "filters": {"subject": "شیمی", "book": selected_book,
                            "grade": selected_grade, "chapter": chapter},
                "detail_status": "pending"}
    return {"type": "roadmap_structure", "user_request": user_request,
            "detected_subject": "شیمی", "detected_book": selected_book,
            "detected_grade": selected_grade,
            "detected_scope": {"chapter": "1", "lesson": None, "topic": "اسید"},
            "roadmap_title": "ساختار اسید و باز", "roadmap_summary": "",
            "level": "beginner",
            "nodes": [n(1, "اسید چیست", "1"), n(2, "باز چیست", "1"),
                      n(3, "خنثی‌سازی", "1")],
            "next_action_label": "شروع"}


def fake_node_detail(node, user_request=""):
    """Mimic plan_node_detail: hydrate one node's rag_task + queries."""
    header = node.get("header", "")
    return {"header": header,
            "description": f"آموزشِ {header}.",
            "learning_goal": f"فهمِ {header}.",
            "rag_task": {"action": "explain_step_by_step",
                         "retrieval_query": header,
                         "retrieval_queries": [header, f"تعریف {header}"],
                         "filters": node.get("filters", {}),
                         "instruction_for_click": "ساده توضیح بده"},
            "completion_check": f"بتوانم {header} را توضیح دهم.",
            "content_types_to_retrieve": ["main_text", "concept", "example"],
            "prerequisites": [],
            "detail_status": "ready"}


def test_structure_returns_lean_pending_nodes_and_persists(monkeypatch):
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_structure", fake_structure)
    r = client.post("/api/roadmaps/generate/structure", json={
        "user_request": "فصل اسید و باز", "role": "student",
        "selected_book": "شیمی ۳", "selected_grade": "12", "session_id": "s1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["type"] == "roadmap_structure"
    assert len(body["nodes"]) == 3
    for n in body["nodes"]:
        # lean: no description/rag_task/retrieval_queries, pending detail
        assert n["detail_status"] == "pending"
        assert "description" not in n or n.get("description") in (None, "")
        assert "rag_task" not in n
        assert n["filters"]["book"] == "شیمی ۳"
    # persisted: GET returns the same pending nodes
    rid = body["roadmap_id"]
    got = client.get(f"/api/roadmaps/{rid}").json()
    assert len(got["nodes"]) == 3
    # NOTE: GET uses the full RoadmapResponse model; pending nodes expose
    # detail_status too (model default is 'ready' but these were saved 'pending')


def test_detail_hydrates_pending_node_and_marks_ready(monkeypatch):
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_structure", fake_structure)
    monkeypatch.setattr(roadmap_routes, "plan_node_detail", fake_node_detail)
    struct = client.post("/api/roadmaps/generate/structure", headers=_h(), json={
        "user_request": "فصل اسید و باز", "role": "student",
        "selected_book": "شیمی ۳", "selected_grade": "12"}).json()
    rid = struct["roadmap_id"]
    nid = struct["nodes"][0]["id"]                    # pending node
    r = client.post(f"/api/roadmaps/{rid}/items/{nid}/detail", headers=_h())
    assert r.status_code == 200, r.text
    node = r.json()
    assert node["detail_status"] == "ready"
    assert node["header"] == "اسید چیست"              # Persian preserved
    assert node["rag_task"]["retrieval_queries"]      # now present
    assert node["rag_task"]["filters"]["book"] == "شیمی ۳"  # locked, not invented


def test_detail_is_idempotent_when_already_ready(monkeypatch):
    """A second /detail call on a ready node must NOT call the LLM again."""
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_structure", fake_structure)
    calls = {"detail": 0}
    def counting_detail(node, user_request=""):
        calls["detail"] += 1
        return fake_node_detail(node, user_request)
    monkeypatch.setattr(roadmap_routes, "plan_node_detail", counting_detail)
    struct = client.post("/api/roadmaps/generate/structure", headers=_h(), json={
        "user_request": "x", "role": "student",
        "selected_book": "شیمی ۳", "selected_grade": "12"}).json()
    rid, nid = struct["roadmap_id"], struct["nodes"][0]["id"]
    client.post(f"/api/roadmaps/{rid}/items/{nid}/detail", headers=_h())
    assert calls["detail"] == 1
    client.post(f"/api/roadmaps/{rid}/items/{nid}/detail", headers=_h())   # already ready
    assert calls["detail"] == 1                              # cache hit, no LLM


def test_detail_is_not_charged_separately(monkeypatch):
    """Opening a lesson hydrates the step's detail and then generates the
    lesson; the learner pays once, for the lesson. The detail call (~110 toman
    of model time) is part of that price, never a second roadmap.node charge."""
    from backend.app.services.billing.entitlement_service import EntitlementService
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_structure", fake_structure)
    monkeypatch.setattr(roadmap_routes, "plan_node_detail", fake_node_detail)
    struct = client.post("/api/roadmaps/generate/structure", headers=_h(), json={
        "user_request": "x", "role": "student",
        "selected_book": "شیمی ۳", "selected_grade": "12"}).json()
    rid, nid = struct["roadmap_id"], struct["nodes"][0]["id"]
    charged = []
    real_reserve = EntitlementService.reserve
    def recording_reserve(self, user_id, feature_key, *a, **k):
        charged.append(feature_key)
        return real_reserve(self, user_id, feature_key, *a, **k)
    monkeypatch.setattr(EntitlementService, "reserve", recording_reserve)
    r = client.post(f"/api/roadmaps/{rid}/items/{nid}/detail", headers=_h())
    assert r.status_code == 200, r.text
    assert r.json()["detail_status"] == "ready"
    assert charged == []


def test_detail_404_missing_node(monkeypatch):
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_structure", fake_structure)
    struct = client.post("/api/roadmaps/generate/structure", headers=_h(), json={
        "user_request": "x", "role": "student",
        "selected_book": "شیمی ۳", "selected_grade": "12"}).json()
    rid = struct["roadmap_id"]
    r = client.post(f"/api/roadmaps/{rid}/items/no-such-node/detail", headers=_h())
    assert r.status_code == 404 and r.json()["error"]["code"] == "ROADMAP_NODE_NOT_FOUND"


def test_structure_502_on_planner_error(monkeypatch):
    def broken(*a, **k):
        raise ValueError("planner_failed: could_not_generate_structure")
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_structure", broken)
    r = client.post("/api/roadmaps/generate/structure",
                    json={"user_request": "x", "role": "student"})
    assert r.status_code == 502 and r.json()["error"]["code"] == "LLM_PROVIDER_ERROR"


@pytest.mark.parametrize(("reply", "code"), [
    ("", "LLM_EMPTY_RESPONSE"),
    ("not-json", "LLM_INVALID_JSON"),
])
def test_structure_planner_classifies_bad_model_output(monkeypatch, reply, code):
    monkeypatch.setattr(roadmap_planner, "chat", lambda *args, **kwargs: reply)

    with pytest.raises(RuntimeError) as error:
        roadmap_planner.plan_roadmap_structure("مشتق")

    assert getattr(error.value, "error_code", None) == code
    assert str(error.value) == code


@pytest.mark.parametrize(("reply", "code"), [
    ("", "LLM_EMPTY_RESPONSE"),
    ("not-json", "LLM_INVALID_JSON"),
])
def test_structure_endpoint_returns_safe_planner_output_code(monkeypatch, reply, code):
    monkeypatch.setattr(roadmap_planner, "chat", lambda *args, **kwargs: reply)
    monkeypatch.setattr(roadmap_routes, "plan_roadmap_structure",
                        roadmap_planner.plan_roadmap_structure)

    response = client.post("/api/roadmaps/generate/structure", json={
        "user_request": "مشتق", "role": "student", "selected_book": "riazi_12",
    })

    assert response.status_code == 502
    assert response.json()["error"]["code"] == code
    assert "not-json" not in response.text


# ---- quiz endpoints ---------------------------------------------------------
def test_generate_quiz_runs_rag_and_llm_and_saves():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    r = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/quiz",
                    headers=_h(), json={"regenerate": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert CALLS["retrieve"] == 1 and CALLS["quiz"] == 1
    assert body["type"] == "roadmap_item_quiz"
    assert body["grounding_status"] == "fully_grounded"
    # the ungrounded (HALLUCINATED) question was dropped by sanitize
    assert len(body["questions"]) == 1
    assert body["questions"][0]["source_chunk_ids"] == ["c1"]
    assert body["questions"][0]["correct_index"] == 0


def test_quiz_cache_hit_skips_llm():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/quiz", headers=_h(),
               json={"regenerate": False})
    assert CALLS["quiz"] == 1
    r2 = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/quiz", headers=_h(),
                     json={"regenerate": False})
    assert r2.status_code == 200
    assert CALLS["quiz"] == 1                      # served from cache, no second LLM call


def test_get_quiz_404_before_generation():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    r = client.get(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/quiz", headers=_h())
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "QUIZ_NOT_FOUND"


def test_get_quiz_after_generation_returns_saved():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/quiz", headers=_h(),
               json={"regenerate": False})
    r = client.get(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/quiz", headers=_h())
    assert r.status_code == 200
    assert len(r.json()["questions"]) == 1
