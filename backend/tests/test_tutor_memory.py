#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The tutor memory contract, run against every adapter.

Mem0Memory runs the real mem0 on a throwaway Chroma client; only the model
calls (chat / embeddings) are faked, so no test touches the network. A future
Memobase adapter must pass the same contract tests.
"""
import hashlib
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

pytest.importorskip("mem0")

import chromadb

from ai.rag import mem0_adapters
from backend.app.services.tutor_memory import LegacyMemory, Mem0Memory, get_tutor_memory
from backend.app.services.tutor_memory import mem0_store


# ---- fakes --------------------------------------------------------------------
class FakeRepo:
    """Just the slice of TutorRepository the memory reads: list_messages."""

    def __init__(self):
        self.rows = {}
        self._t = datetime(2026, 10, 1, 8, 0, 0)

    def add(self, session_id, author, text):
        self._t += timedelta(seconds=1)
        self.rows.setdefault(session_id, []).append(
            SimpleNamespace(author=author, text=text, created_at=self._t))

    def list_messages(self, session_id):
        return list(self.rows.get(session_id, []))


def _vec(text):
    """Deterministic 8-dim embedding: equal texts land on equal vectors."""
    digest = hashlib.sha256(str(text).encode()).digest()
    return [b / 255.0 for b in digest[:8]]


@pytest.fixture
def fake_models(monkeypatch):
    calls = {"embed": 0, "chat": 0, "messages": None}
    facts = {"next": []}

    def fake_embed(texts, **_kw):
        calls["embed"] += 1
        return [_vec(t) for t in texts]

    def fake_chat(messages, **_kw):
        calls["chat"] += 1
        calls["messages"] = messages
        return json.dumps({"memory": [{"text": t} for t in facts["next"]]},
                          ensure_ascii=False)

    monkeypatch.setattr(mem0_adapters, "embed_texts", fake_embed)
    monkeypatch.setattr(mem0_adapters, "chat", fake_chat)
    return SimpleNamespace(calls=calls, facts=facts)


def _mem0(repo, tmp_path):
    client = chromadb.EphemeralClient()
    turns = mem0_adapters.make_memory(f"t_{tmp_path.name}", client,
                                      str(tmp_path / "turns.db"))
    facts = mem0_store.make_facts_memory(f"f_{tmp_path.name}", client,
                                         str(tmp_path / "facts.db"))
    # extraction runs inline so the tests can see its effect immediately
    return Mem0Memory(repo, turns=turns, facts=facts, run_async=lambda fn: fn())


def _converse(memory, repo, sid, pairs):
    """Persist each turn the way TutorService does: DB row, then memory."""
    for user_text, ai_text in pairs:
        repo.add(sid, "user", user_text)
        repo.add(sid, "ai", ai_text)
        memory.remember(sid, "user", user_text)
        memory.remember(sid, "assistant", ai_text)
        memory.extract(sid, user_text, ai_text)


@pytest.fixture(params=["legacy", "mem0"])
def memory_and_repo(request, tmp_path, fake_models):
    repo = FakeRepo()
    if request.param == "legacy":
        return LegacyMemory(repo), repo
    return _mem0(repo, tmp_path), repo


# ---- the contract ---------------------------------------------------------------
def test_recent_is_last_n_oldest_first_with_chat_roles(memory_and_repo):
    memory, repo = memory_and_repo
    _converse(memory, repo, "s1", [(f"سؤال {i}", f"جواب {i}") for i in range(6)])
    recent = memory.recent("s1", 4)
    assert recent == [
        {"role": "user", "content": "سؤال 4"},
        {"role": "assistant", "content": "جواب 4"},
        {"role": "user", "content": "سؤال 5"},
        {"role": "assistant", "content": "جواب 5"},
    ]


def test_followup_sees_the_answer_written_just_before(memory_and_repo):
    """The «ساده‌تر توضیح بده» chip is sent right after an answer lands."""
    memory, repo = memory_and_repo
    _converse(memory, repo, "s1", [("استوکیومتری چیه؟", "استوکیومتری یعنی ...")])
    assert memory.recent("s1", 8)[-1] == {"role": "assistant",
                                          "content": "استوکیومتری یعنی ..."}


def test_sessions_do_not_share_memory(memory_and_repo):
    memory, repo = memory_and_repo
    _converse(memory, repo, "s1", [("الف", "ب")])
    _converse(memory, repo, "s2", [("ج", "د")])
    assert [m["content"] for m in memory.recent("s2", 8)] == ["ج", "د"]


def test_unknown_session_is_empty(memory_and_repo):
    memory, _ = memory_and_repo
    assert memory.recent("nope", 8) == []
    assert memory.recall("nope", "هر چیزی") == []


def test_forget_session_clears_it(memory_and_repo):
    memory, repo = memory_and_repo
    _converse(memory, repo, "s1", [("الف", "ب")])
    memory.forget_session("s1")
    repo.rows.pop("s1")                      # the chat row is deleted with it
    assert memory.recent("s1", 8) == []


# ---- mem0 specifics -------------------------------------------------------------
@pytest.fixture
def mem0_memory(tmp_path, fake_models):
    repo = FakeRepo()
    return _mem0(repo, tmp_path), repo, fake_models


def test_recall_returns_facts_only_once_the_chat_outgrows_the_window(mem0_memory):
    memory, repo, models = mem0_memory
    models.facts["next"] = ["صورت مسئله: ۲ مول H2 با ۱ مول O2"]
    _converse(memory, repo, "s1", [("مسئله را حل کن", "باشه")])
    # short chat: everything is still in `recent`, so no search call at all
    embeds_before = models.calls["embed"]
    assert memory.recall("s1", "مسئله", window=8) == []
    assert models.calls["embed"] == embeds_before
    models.facts["next"] = []
    _converse(memory, repo, "s1", [(f"س{i}", f"ج{i}") for i in range(5)])
    assert memory.recall("s1", "مسئله", window=8) == ["صورت مسئله: ۲ مول H2 با ۱ مول O2"]


def test_recall_is_scoped_to_its_session(mem0_memory):
    memory, repo, models = mem0_memory
    models.facts["next"] = ["واقعیت گفتگوی اول"]
    _converse(memory, repo, "s1", [(f"س{i}", f"ج{i}") for i in range(6)])
    models.facts["next"] = []
    _converse(memory, repo, "s2", [(f"س{i}", f"ج{i}") for i in range(6)])
    assert memory.recall("s2", "واقعیت", window=8) == []


def test_old_chat_is_imported_from_the_db_once(mem0_memory):
    """A chat that began before TUTOR_MEMORY=mem0 still has its history."""
    memory, repo, _ = mem0_memory
    for i in range(5):
        repo.add("old", "user", f"قدیم س{i}")
        repo.add("old", "ai", f"قدیم ج{i}")
    first = memory.recent("old", 4)
    assert [m["content"] for m in first] == ["قدیم س3", "قدیم ج3", "قدیم س4", "قدیم ج4"]
    # now in mem0: a new turn lands after the imported ones
    _converse(memory, repo, "old", [("جدید", "پاسخ جدید")])
    assert [m["content"] for m in memory.recent("old", 3)] == ["قدیم ج4", "جدید", "پاسخ جدید"]


def test_recent_falls_back_to_db_when_mem0_missed_the_last_turn(mem0_memory):
    """A failed `remember` must never hand the follow-up a stale answer."""
    memory, repo, _ = mem0_memory
    _converse(memory, repo, "s1", [("الف", "ب")])
    repo.add("s1", "user", "ج")
    repo.add("s1", "ai", "د")                # persisted, but never reached mem0
    assert [m["content"] for m in memory.recent("s1", 8)] == ["الف", "ب", "ج", "د"]


def test_mem0_failure_degrades_to_legacy_behaviour(mem0_memory, monkeypatch):
    memory, repo, _ = mem0_memory
    _converse(memory, repo, "s1", [("الف", "ب")])

    def boom(*a, **kw):
        raise RuntimeError("chroma down")

    monkeypatch.setattr(memory._turns, "get_all", boom)
    monkeypatch.setattr(memory._turns, "add", boom)
    monkeypatch.setattr(memory._facts, "search", boom)
    assert [m["content"] for m in memory.recent("s1", 8)] == ["الف", "ب"]
    assert memory.recall("s1", "x", window=0) == []
    memory.remember("s1", "user", "بدون خطا")      # swallowed, logged


def _sqlite_texts(store):
    """Every learner/assistant text mem0 keeps in its SQLite side tables."""
    with store.db._lock:
        rows = store.db.connection.execute(
            "SELECT content FROM messages UNION ALL "
            "SELECT old_memory FROM history UNION ALL "
            "SELECT new_memory FROM history").fetchall()
    return {r[0] for r in rows if r[0]}


def test_forget_session_leaves_no_learner_text_anywhere(mem0_memory):
    """A deleted chat's words must be gone from Chroma AND mem0's SQLite
    (`messages` keeps the last turns for extraction context, `history` keeps
    every ADD/DELETE with the full text)."""
    memory, repo, models = mem0_memory
    models.facts["next"] = ["واقعیت محرمانه"]
    _converse(memory, repo, "gone", [("متن محرمانه", "جواب محرمانه")] * 2)
    models.facts["next"] = ["واقعیت دیگر"]
    _converse(memory, repo, "kept", [("متن دیگر", "جواب دیگر")])
    memory.forget_session("gone")
    for store in (memory._turns, memory._facts):
        assert store.get_all(filters={"run_id": "gone"}, top_k=100)["results"] == []
        texts = _sqlite_texts(store)
        assert not {t for t in texts if "محرمانه" in t}, texts
    # the other chat is untouched
    assert memory._facts.get_all(filters={"run_id": "kept"}, top_k=100)["results"]
    assert "متن دیگر" in _sqlite_texts(memory._turns) | _sqlite_texts(memory._facts)


def test_forget_session_handles_more_than_a_page(mem0_memory):
    """Chroma's list() pages at 100; a long chat must be removed completely."""
    memory, repo, _ = mem0_memory
    _converse(memory, repo, "long", [(f"س{i}", f"ج{i}") for i in range(60)])
    memory.forget_session("long")
    assert memory._turns.get_all(filters={"run_id": "long"}, top_k=1000)["results"] == []


def test_extraction_runs_on_the_background_worker(tmp_path, fake_models):
    """The real path: extraction on the shared single-worker executor."""
    repo = FakeRepo()
    client = chromadb.EphemeralClient()
    turns = mem0_adapters.make_memory(f"t_{tmp_path.name}", client,
                                      str(tmp_path / "turns.db"))
    facts = mem0_adapters.make_memory(f"f_{tmp_path.name}", client,
                                      str(tmp_path / "facts.db"))
    memory = Mem0Memory(repo, turns=turns, facts=facts)       # default executor
    fake_models.facts["next"] = ["از رشتهٔ پس‌زمینه"]
    memory.extract("bg", "سؤال", "جواب")
    mem0_store._EXECUTOR.submit(lambda: None).result(timeout=30)   # one worker: FIFO
    got = facts.get_all(filters={"run_id": "bg"}, top_k=10)["results"]
    assert [f["memory"] for f in got] == ["از رشتهٔ پس‌زمینه"]


def test_extraction_sends_the_short_tutor_prompt_not_mem0s(mem0_memory):
    """mem0's own extraction prompt is ~8k tokens of English sent on every
    message; the facts store must send ours instead."""
    memory, repo, fake_models = mem0_memory
    fake_models.facts["next"] = ["دانش‌آموز مسئلهٔ قایق با جرم ۴۰۰kg را پرسید"]
    _converse(memory, repo, "s", [("قایق ۴۰۰kg ...", "جواب")])
    system, user = fake_models.calls["messages"]
    assert system == {"role": "system", "content": mem0_store.FACT_EXTRACTION_PROMPT}
    assert len(system["content"]) < 2000
    assert "قایق ۴۰۰kg" in user["content"]
    got = memory._facts.get_all(filters={"run_id": "s"}, top_k=10)["results"]
    assert [f["memory"] for f in got] == ["دانش‌آموز مسئلهٔ قایق با جرم ۴۰۰kg را پرسید"]


def test_extraction_sees_only_the_tail_of_a_long_answer(mem0_memory):
    """mem0 sends the new exchange whole, and an answer runs up to 2000 tokens."""
    memory, repo, fake_models = mem0_memory
    answer = "شروع‌جواب " + "ب" * 5000 + " نتیجه‌نهایی"
    _converse(memory, repo, "s", [("سؤال", answer)])
    new_messages = fake_models.calls["messages"][1]["content"].split("## New Messages")[1]
    assert "نتیجه‌نهایی" in new_messages
    assert "شروع‌جواب" not in new_messages
    assert len(new_messages) < 1200
    # the chat itself keeps the whole answer for follow-ups
    assert memory.recent("s", 2)[1]["content"] == answer


def test_embedding_calls_fail_fast(monkeypatch):
    """remember/recall run inside the request: a slow embedding service must
    cost one short attempt, not the default retry budget."""
    seen = {}

    def fake_embed(texts, **kw):
        seen.update(kw)
        return [[0.0] for _ in texts]

    monkeypatch.setattr(mem0_adapters, "embed_texts", fake_embed)
    mem0_adapters.ClientsEmbedder().embed("x", "add")
    assert seen["attempts"] == 1
    assert seen["timeout"] <= 15


def test_empty_text_is_not_stored(mem0_memory):
    memory, repo, models = mem0_memory
    before = models.calls["embed"]
    memory.remember("s1", "user", "   ")
    assert models.calls["embed"] == before


# ---- selection --------------------------------------------------------------------
def test_factory_defaults_to_legacy(monkeypatch):
    from backend.app.config import settings
    monkeypatch.setattr(settings, "TUTOR_MEMORY", "legacy")
    assert isinstance(get_tutor_memory(FakeRepo()), LegacyMemory)


def test_factory_falls_back_to_legacy_when_mem0_cannot_start(monkeypatch):
    from backend.app.config import settings
    monkeypatch.setattr(settings, "TUTOR_MEMORY", "mem0")

    def boom():
        raise RuntimeError("no mem0 here")

    monkeypatch.setattr(mem0_store, "_shared_stores", boom)
    assert isinstance(get_tutor_memory(FakeRepo()), LegacyMemory)
