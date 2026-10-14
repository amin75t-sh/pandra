#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TutorService reads and writes its conversation memory through TutorMemory.

A recording memory stands in for the adapter, so these tests pin the wiring —
what goes in, what comes out — independent of mem0.
"""
import json

import pytest

from ai.rag import intent_router, retrieve
from backend.app.services import tutor_service as tutor_service_mod
from backend.app.services.tutor_rag_service import TutorRagService
from backend.tests.test_tutor import (  # noqa: F401  (_setup is an autouse fixture)
    _as_events, _auth, _login, _parse_sse, _setup, client)


class RecordingMemory:
    def __init__(self, recent=None, notes=None):
        self._recent = recent or []
        self._notes = notes or []
        self.recent_calls, self.recall_calls = [], []
        self.remembered, self.extracted, self.forgotten = [], [], []

    def recent(self, session_id, n):
        self.recent_calls.append((session_id, n))
        return list(self._recent)

    def recall(self, session_id, query, window=8):
        self.recall_calls.append((session_id, query, window))
        return list(self._notes)

    def remember(self, session_id, role, text):
        self.remembered.append((session_id, role, text))

    def extract(self, session_id, user_text, ai_text):
        self.extracted.append((session_id, user_text, ai_text))

    def forget_session(self, session_id):
        self.forgotten.append(session_id)


def _use(monkeypatch, memory):
    monkeypatch.setattr(tutor_service_mod, "get_tutor_memory", lambda repo: memory)


def _plan_as_question(monkeypatch, seen=None):
    def fake_classify(message, history=None, subject=None, **kw):
        if seen is not None:
            seen.update(history=history, **kw)
        return {"intent": "rag_question", "standalone_query": message}
    monkeypatch.setattr(tutor_service_mod, "classify_intent", fake_classify)


def _capture_reply(monkeypatch, seen):
    def fake(self, subject, text, role="student", history=None, plan=None,
             original_text=None, **kw):
        seen.update(history=history, **kw)
        return {"text": "جواب پاندرابات", "grounding_status": "grounded",
                "sources": [{"book": "شیمی ۳", "grade": "12", "chapter": "1",
                             "page_start": 13, "chunk_id": "c1"}]}
    monkeypatch.setattr(TutorRagService, "generate_reply", fake)


def _new_chat(h):
    return client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                       headers=h).json()["id"]


# ---- reads ------------------------------------------------------------------------
def test_history_and_notes_come_from_memory(monkeypatch):
    previous = [{"role": "user", "content": "استوکیومتری چیه؟"},
                {"role": "assistant", "content": "استوکیومتری یعنی ..."}]
    memory = RecordingMemory(recent=previous, notes=["صورت مسئله: ۲ مول H2"])
    _use(monkeypatch, memory)
    planned, answered = {}, {}
    _plan_as_question(monkeypatch, planned)
    _capture_reply(monkeypatch, answered)
    h = _auth(_login())
    sid = _new_chat(h)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "ساده‌تر توضیح بده"}, headers=h)
    assert r.status_code == 200, r.text
    assert memory.recent_calls == [(sid, tutor_service_mod.MAX_HISTORY_TURNS)]
    assert memory.recall_calls == [(sid, "ساده‌تر توضیح بده",
                                    tutor_service_mod.MAX_HISTORY_TURNS)]
    assert planned["history"] == previous
    assert planned["notes"] == ["صورت مسئله: ۲ مول H2"]
    assert answered["history"] == previous
    assert answered["notes"] == ["صورت مسئله: ۲ مول H2"]


def test_no_notes_kwarg_when_there_are_none(monkeypatch):
    """Callers that predate `notes` keep working: it is only passed when set."""
    _use(monkeypatch, RecordingMemory())
    answered = {}
    _plan_as_question(monkeypatch)
    _capture_reply(monkeypatch, answered)
    h = _auth(_login())
    client.post(f"/api/app/tutor/sessions/{_new_chat(h)}/messages",
                json={"text": "سؤال"}, headers=h)
    assert "notes" not in answered


# ---- writes -----------------------------------------------------------------------
def test_reply_is_remembered_and_extracted(monkeypatch):
    memory = RecordingMemory()
    _use(monkeypatch, memory)
    _plan_as_question(monkeypatch)
    _capture_reply(monkeypatch, {})
    h = _auth(_login())
    sid = _new_chat(h)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "موازنه چیه؟"}, headers=h)
    ai_text = memory.remembered[1][2]
    assert memory.remembered == [(sid, "user", "موازنه چیه؟"),
                                 (sid, "assistant", ai_text)]
    assert "جواب پاندرابات" in ai_text
    assert memory.extracted == [(sid, "موازنه چیه؟", ai_text)]


def test_streamed_reply_is_remembered_before_done(monkeypatch):
    memory = RecordingMemory()
    _use(monkeypatch, memory)
    _plan_as_question(monkeypatch)

    def fake_stream(self, subject, text, role="student", history=None,
                    plan=None, original_text=None, **_kw):
        return {"grounding_status": "direct", "sources": []}, iter(["سلام ", "دنیا"])

    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(fake_stream))
    h = _auth(_login())
    sid = _new_chat(h)
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "سلام"}, headers=h) as r:
        body = "".join(r.iter_text())
    assert any(e["event"] == "done" for e in _parse_sse(body))
    assert memory.remembered == [(sid, "user", "سلام"), (sid, "assistant", "سلام دنیا")]
    assert memory.extracted == [(sid, "سلام", "سلام دنیا")]


def test_deleting_a_chat_forgets_it(monkeypatch):
    memory = RecordingMemory()
    _use(monkeypatch, memory)
    h = _auth(_login())
    sid = _new_chat(h)
    assert client.delete(f"/api/app/tutor/sessions/{sid}", headers=h).status_code in (200, 204)
    assert memory.forgotten == [sid]


# ---- end to end on the real mem0 adapter ---------------------------------------------
def test_followup_chip_sees_the_previous_answer_on_mem0(monkeypatch, tmp_path):
    pytest.importorskip("mem0")
    import chromadb

    from ai.rag import mem0_adapters
    from backend.app.services.tutor_memory import Mem0Memory

    monkeypatch.setattr(mem0_adapters, "embed_texts",
                        lambda texts, **kw: [[float(len(t) % 7), 1.0] for t in texts])
    monkeypatch.setattr(mem0_adapters, "chat", lambda messages, **kw: '{"memory": []}')
    client_ = chromadb.EphemeralClient()
    turns = mem0_adapters.make_memory(f"t_{tmp_path.name}", client_,
                                      str(tmp_path / "t.db"))
    facts = mem0_adapters.make_memory(f"f_{tmp_path.name}", client_,
                                      str(tmp_path / "f.db"))
    monkeypatch.setattr(
        tutor_service_mod, "get_tutor_memory",
        lambda repo: Mem0Memory(repo, turns=turns, facts=facts,
                                run_async=lambda fn: fn()))
    _plan_as_question(monkeypatch)
    answered = {}
    _capture_reply(monkeypatch, answered)
    h = _auth(_login())
    sid = _new_chat(h)
    first = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                        json={"text": "استوکیومتری چیه؟"}, headers=h).json()
    # stored in mem0 by the request itself — not rebuilt from the DB later
    stored = turns.get_all(filters={"run_id": sid}, top_k=100)["results"]
    assert sorted((r["role"], r["memory"]) for r in stored) == sorted(
        [("user", "استوکیومتری چیه؟"), ("assistant", first["ai"]["text"])])
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "ساده‌تر توضیح بده"}, headers=h)
    assert answered["history"] == [
        {"role": "user", "content": "استوکیومتری چیه؟"},
        {"role": "assistant", "content": first["ai"]["text"]},
    ]


# ---- notes reach the prompts --------------------------------------------------------
def test_grounded_answer_prompt_carries_the_notes():
    hits = [{"payload": {"book": "شیمی ۳", "grade": "12", "chapter": "1",
                         "page_start": 13, "normalized_text": "متن"}}]
    with_notes = retrieve._answer_msgs("پرسش", hits, "student", "شیمی",
                                       notes=["صورت مسئله: ۲ مول H2"])
    without = retrieve._answer_msgs("پرسش", hits, "student", "شیمی")
    assert "صورت مسئله: ۲ مول H2" in with_notes[0]["content"]
    assert with_notes[0]["content"].startswith(without[0]["content"])
    assert with_notes[1:] == without[1:]


def test_direct_answer_prompt_carries_the_notes():
    msgs = retrieve._direct_msgs("ساده‌تر بگو", "شیمی", [], notes=["موضوع: موازنه"])
    assert "موضوع: موازنه" in msgs[0]["content"]
    assert "موضوع: موازنه" not in retrieve._direct_msgs("x", "شیمی", [])[0]["content"]


def test_router_sees_the_notes(monkeypatch):
    seen = {}

    def fake_chat(messages, **_kw):
        seen["user"] = messages[1]["content"]
        return json.dumps({"intent": "followup", "standalone_query": "x"})

    monkeypatch.setattr(intent_router, "chat", fake_chat)
    intent_router.classify("همون مسئله رو حل کن",
                           history=[{"role": "user", "content": "سلام"}],
                           subject="شیمی", notes=["صورت مسئله: ۲ مول H2"])
    assert "صورت مسئله: ۲ مول H2" in seen["user"]
