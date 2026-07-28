#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Intent router tests + history/branching tests for the tutor chat.

Covers issue #01 (no conversation memory): the router classifies follow-up vs
standalone question, the prompt builder splices history into the right place,
and the service picks the direct vs RAG branch accordingly. The LLM is mocked;
no network is touched."""
import json
import inspect

import pytest

import ai.rag.intent_router as IR
from ai.rag.intent_router import classify, RAG_QUESTION, FOLLOWUP
from ai.rag.retrieve import _answer_msgs, _direct_msgs


def _fake_chat(payload_obj):
    """Return a function that ignores input and returns the given object as JSON
    string (mirrors test_subject_router's helper)."""
    def _f(messages, max_tokens=200, temperature=0.0):
        return json.dumps(payload_obj, ensure_ascii=False)
    return _f


# ---- deterministic: no history -> rag_question, no LLM call -----------------
def test_no_history_is_rag_question_without_llm(monkeypatch):
    """First turn of a session is trivially standalone -> no router call."""
    called = {"n": 0}

    def _should_not_be_called(*a, **k):
        called["n"] += 1
        return "[]"
    monkeypatch.setattr(IR, "chat", _should_not_be_called)

    r = classify("استوکیومتری چیه؟", history=[], subject="شیمی")
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "استوکیومتری چیه؟"
    assert r["reason"] == "no_history"
    assert called["n"] == 0    # the LLM was NOT called


def test_empty_message_is_rag_question():
    r = classify("")
    assert r["intent"] == RAG_QUESTION
    assert r["reason"] == "empty_message"


# ---- LLM classification -----------------------------------------------------
def test_followup_detected(monkeypatch):
    """The real user complaint: after asking about stoichiometry, «خیلی ساده
    توضیح بده» must be classified as a follow-up, not sent to the vector store."""
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "followup", "standalone_query": "خیلی ساده توضیح بده",
         "reason": "درخواست ساده‌سازی"}))
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    r = classify("خیلی ساده توضیح بده", history=history, subject="شیمی")
    assert r["intent"] == FOLLOWUP


def test_standalone_rewrite_for_rag(monkeypatch):
    """A bare «یک مثال بده» must be rewritten into a standalone query before
    retrieval, so the vector store can match textbook chunks."""
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "rag_question",
         "standalone_query": "یک مثال حل‌شده از استوکیومتری بده",
         "reason": "بازنویسی مستقل"}))
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    r = classify("یک مثال بده", history=history, subject="شیمی")
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "یک مثال حل‌شده از استوکیومتری بده"


# ---- safe fallbacks: a malformed model output must never break the tutor ---
def test_malformed_output_falls_back(monkeypatch):
    monkeypatch.setattr(IR, "chat", lambda *a, **k: "this is not json")
    r = classify("hi", history=[{"role": "user", "content": "x"}])
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "hi"
    assert r["reason"] == "router_output_unavailable"


def test_unknown_intent_falls_back(monkeypatch):
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "banana"}))
    r = classify("hi", history=[{"role": "user", "content": "x"}])
    assert r["intent"] == RAG_QUESTION
    assert r["reason"] == "router_unknown_intent_fallback"


def test_provider_error_falls_back(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(IR, "chat", _boom)
    r = classify("hi", history=[{"role": "user", "content": "x"}])
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "hi"
    # router retried then gave up deterministically
    assert r["reason"] == "router_output_unavailable"


def test_empty_standalone_query_uses_original(monkeypatch):
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": ""}))
    r = classify("فرمول آب", history=[{"role": "user", "content": "x"}])
    assert r["standalone_query"] == "فرمول آب"


# ---- _answer_msgs splices history in the right place -----------------------
def _hit(text="متن منبع"):
    return {"payload": {"book": "شیمی ۳", "grade": "12", "chapter": "1",
                        "page_start": 23, "normalized_text": text}}


def test_answer_msgs_without_history_unchanged():
    """history=None keeps the original two-message shape (CLI / legacy callers)."""
    msgs = _answer_msgs("q", [_hit()], "student", "شیمی", history=None)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"
    assert "منابع:" in msgs[1]["content"]
    assert msgs[1]["content"].endswith("پرسش: q")


def test_answer_msgs_splices_history_between_system_and_final_user():
    """History must sit AFTER the system persona and BEFORE the final grounded
    user message, so the model can resolve follow-ups against the chunks."""
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    msgs = _answer_msgs("خیلی ساده توضیح بده", [_hit()], "student", "شیمی",
                        history=history)
    assert len(msgs) == 4
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    # the final user message is still the grounded one (منابع + پرسش)
    assert "منابع:" in msgs[-1]["content"]
    assert msgs[-1]["content"].endswith("پرسش: خیلی ساده توضیح بده")


def test_direct_msgs_has_no_grounding_clamp():
    """The direct (follow-up) prompt must NOT carry the «answer only from sources
    / say not found» clamp, otherwise follow-ups would still bounce back."""
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    msgs = _direct_msgs("خیلی ساده توضیح بده", "شیمی", history=history)
    assert msgs[0]["role"] == "system"
    assert "فقط بر اساس" not in msgs[0]["content"]
    assert "یافت نشد" not in msgs[0]["content"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]


# ---- service layer: branch on intent, thread history -----------------------
# We reuse the test_tutor harness (in-memory DB + TestClient + auth helpers)
# rather than re-setting up the FastAPI app. Importing the module applies the
# dependency override once at module load.
from backend.tests.test_tutor import client, _auth, _login  # noqa: E402
from backend.app.services.tutor_rag_service import TutorRagService  # noqa: E402


def test_service_picks_direct_branch_for_followup(monkeypatch):
    """A follow-up intent must call direct_reply (no retrieval), not
    generate_reply — so bare «خیلی ساده توضیح بده» never hits the «not found»
    fallback. We patch classify_intent directly so the branch is deterministic
    and does not depend on session/history state."""
    import backend.app.services.tutor_service as TS
    calls = {"direct": 0, "generate": 0}

    def _direct(self, subject, text, history=None):
        calls["direct"] += 1
        return {"text": f"ساده: {text}", "grounding_status": "direct", "sources": []}

    def _generate(self, subject, text, role="student", history=None):
        calls["generate"] += 1
        return {"text": "grounded", "grounding_status": "grounded", "sources": []}
    monkeypatch.setattr(TutorRagService, "direct_reply", _direct)
    monkeypatch.setattr(TutorRagService, "generate_reply", _generate)
    monkeypatch.setattr(TS, "classify_intent",
                        lambda *a, **k: {"intent": "followup",
                                         "standalone_query": "خیلی ساده توضیح بده",
                                         "reason": "t"})

    h = _auth(_login(phone="09990000001"))   # fresh user -> fresh session
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "خیلی ساده توضیح بده"}, headers=h)
    assert r.status_code == 200, r.text
    assert calls["direct"] == 1
    assert calls["generate"] == 0
    assert r.json()["ai"]["text"] == "ساده: خیلی ساده توضیح بده"


def test_service_threads_history_into_generate_reply(monkeypatch):
    """A standalone question must pass history through to generate_reply so the
    model can resolve multi-turn context even on the grounded path. Each turn
    here is forced to rag_question; history accumulates the prior turns."""
    import backend.app.services.tutor_service as TS
    captured = {}

    def _generate(self, subject, text, role="student", history=None):
        captured.setdefault("histories", []).append(history)
        captured["text"] = text
        return {"text": "ok", "grounding_status": "grounded", "sources": []}
    monkeypatch.setattr(TutorRagService, "generate_reply", _generate)
    monkeypatch.setattr(TutorRagService, "direct_reply",
                        lambda self, s, t, history=None: {})
    monkeypatch.setattr(TS, "classify_intent",
                        lambda msg, history=None, subject=None: {
                            "intent": "rag_question",
                            "standalone_query": msg, "reason": "t"})

    h = _auth(_login(phone="09990000002"))   # fresh user -> fresh session
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "استوکیومتری چیه؟"}, headers=h)   # history=[] (turn 1)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "یک مثال بده"}, headers=h)        # history=2 (turn 2)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "فرمول آب چیست؟"}, headers=h)     # history=4 (turn 3)
    # turn 3 saw the two prior turns (2 user + 2 assistant = 4 messages)
    last_history = captured["histories"][-1]
    assert last_history is not None
    assert len(last_history) == 4
    # history roles are OpenAI-shaped (assistant, not the DB's "ai")
    assert all(m["role"] in ("user", "assistant") for m in last_history)
    # the original message was used as the retrieval query (standalone_query=msg)
    assert captured["text"] == "فرمول آب چیست؟"


def test_history_capped_to_max_turns(monkeypatch):
    """History must be capped to MAX_HISTORY_TURNS so token cost stays bounded
    on long sessions."""
    import backend.app.services.tutor_service as TS
    from backend.app.services.tutor_service import MAX_HISTORY_TURNS
    captured = {}

    def _generate(self, subject, text, role="student", history=None):
        captured["history"] = history
        return {"text": "ok", "grounding_status": "grounded", "sources": []}
    monkeypatch.setattr(TutorRagService, "generate_reply", _generate)
    monkeypatch.setattr(TutorRagService, "direct_reply",
                        lambda self, s, t, history=None: {})
    monkeypatch.setattr(TS, "classify_intent",
                        lambda msg, history=None, subject=None: {
                            "intent": "rag_question",
                            "standalone_query": msg, "reason": "t"})

    h = _auth(_login(phone="09990000003"))   # fresh user -> fresh session
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    # send MORE than MAX_HISTORY_TURNS messages (each = 1 user + 1 ai row)
    for i in range(MAX_HISTORY_TURNS + 5):
        client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": f"q{i}"}, headers=h)
    # the last call's history must be capped to MAX_HISTORY_TURNS rows
    assert len(captured["history"]) <= MAX_HISTORY_TURNS


def test_answer_accepts_history_kwarg():
    """Public answer() / answer_stream() / answer_direct[_stream] must accept the
    new history kwarg without changing their positional call shape."""
    from ai.rag.retrieve import (answer, answer_stream, answer_direct,
                                 answer_direct_stream)
    for fn in (answer, answer_stream, answer_direct, answer_direct_stream):
        sig = inspect.signature(fn)
        assert "history" in sig.parameters
        assert sig.parameters["history"].default is None
