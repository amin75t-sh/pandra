#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roadmap Module API tests. LLM and RAG layers are mocked (no network)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.roadmaps  # noqa: F401  register models
from backend.app.services import roadmap_planner_service as planner_mod
from backend.app.services import roadmap_lesson_service as lesson_mod
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService

# ---- in-memory DB shared across connections --------------------------------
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

# ---- fakes -----------------------------------------------------------------
CALLS = {"planner": 0, "lesson": 0, "retrieve": 0}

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

@pytest.fixture(autouse=True)
def _mocks(monkeypatch):
    CALLS.update(planner=0, lesson=0, retrieve=0)
    monkeypatch.setattr(planner_mod, "plan_roadmap", fake_roadmap)
    monkeypatch.setattr(lesson_mod, "generate_lesson", fake_generate_lesson)
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", fake_retrieve_sufficient)
    yield

def _make_roadmap():
    r = client.post("/api/roadmaps/generate", json={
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
                    json={"regenerate": False})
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
                       json={"regenerate": False}).json()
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
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", json={"regenerate": False})
    n_lesson_after_first = CALLS["lesson"]
    # second call with regenerate=false must NOT call the LLM again
    r2 = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", json={"regenerate": False})
    assert r2.status_code == 200
    assert CALLS["lesson"] == n_lesson_after_first

def test_regenerate_calls_llm_again():
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", json={"regenerate": False})
    before = CALLS["lesson"]
    client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", json={"regenerate": True})
    assert CALLS["lesson"] == before + 1

def test_insufficient_context(monkeypatch):
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", fake_retrieve_empty)
    rm = _make_roadmap()
    nid = rm["nodes"][0]["id"]
    body = client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson",
                       json={"regenerate": True}).json()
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
        client.post(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson", json={"regenerate": True})
    finally:
        m.RoadmapRagContextService.retrieve = orig
    assert captured["filters"]["chapter"] == "1"
    assert captured["filters"]["subject"] == "شیمی"

def test_404_missing_roadmap():
    r = client.get("/api/roadmaps/does-not-exist")
    assert r.status_code == 404 and r.json()["error"]["code"] == "ROADMAP_NOT_FOUND"

def test_404_missing_node():
    rid = _make_roadmap()["roadmap_id"]
    r = client.post(f"/api/roadmaps/{rid}/items/nope/lesson", json={"regenerate": True})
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
    r = client.get(f"/api/roadmaps/{rm['roadmap_id']}/items/{nid}/lesson")
    assert r.status_code == 404 and r.json()["error"]["code"] == "LESSON_NOT_FOUND"
