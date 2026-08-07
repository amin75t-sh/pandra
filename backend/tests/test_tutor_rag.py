#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for the TutorRagService boundary.

Exercises the REAL wiring — query normalizer -> retrieve_multi -> answer — with
only the external provider calls (embed / rerank / chat) mocked and a fake vector
store injected. No network, no credentials.
"""
import pytest

from backend.app.services.tutor_rag_service import TutorRagService
import ai.rag.retrieve as retrieve_mod
import ai.rag.query_normalizer as qn_mod


class FakeStore:
    """Minimal stand-in for ChromaStore.query()."""
    def __init__(self, chunks):
        self._chunks = chunks

    def query(self, vector, k=20, where=None):
        # emulate subject-scoped retrieval: only return chunks matching `where`
        out = self._chunks
        if where:
            out = [c for c in out
                   if all(c["payload"].get(kk) == vv for kk, vv in where.items())]
        return [{"payload": c["payload"], "score": c["score"]} for c in out[:k]]


def _chunk(cid, subject, text, score=0.9):
    # padded past retrieve.MIN_CHUNK_CHARS: retrieval drops crumb-sized chunks
    # (TOC pages, figure labels), and real chunks run ~665 chars at the median
    body = text if len(text) >= 160 else text + " توضیح تکمیلی کتاب درسی." * 8
    return {"payload": {"id": cid, "subject": subject, "book": "شیمی ۳",
                        "grade": "12", "chapter": "1", "page_start": 13,
                        "type": "main_text", "normalized_text": body},
            "score": score}


@pytest.fixture(autouse=True)
def _mock_providers(monkeypatch):
    # embeddings: one vector per query (values irrelevant to the fake store)
    monkeypatch.setattr(retrieve_mod, "embed_texts",
                        lambda texts, *a, **k: [[0.0] for _ in texts])
    # rerank: identity order, descending score
    monkeypatch.setattr(retrieve_mod, "rerank",
                        lambda query, docs: [{"index": i, "document": d, "score": 1.0 - i * 0.1}
                                             for i, d in enumerate(docs)])
    # chat used by answer(): canned grounded reply
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "اسید ماده‌ای ترش‌مزه است (کتاب شیمی ۳، صفحه ۱۳).")
    # chat used by the query normalizer: force its graceful deterministic fallback
    monkeypatch.setattr(qn_mod, "chat",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    yield


def test_grounded_reply_from_subject_corpus():
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است."),
                       _chunk("c2", "شیمی", "باز تلخ‌مزه است.")])
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "اسید چیست؟")
    assert out["grounding_status"] == "grounded"
    assert "اسید" in out["text"]
    assert out["sources"] and out["sources"][0]["chunk_id"] == "c1"


def test_insufficient_when_no_hits_returns_persian_fallback():
    store = FakeStore([])                       # corpus returns nothing
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "سوال نامرتبط")
    assert out["grounding_status"] == "insufficient"
    assert out["sources"] == []
    assert "شیمی" in out["text"]                # honest, references the subject


def test_retrieval_is_subject_scoped():
    # store holds both شیمی and ریاضی chunks; a شیمی query must not surface ریاضی
    store = FakeStore([_chunk("m1", "ریاضی", "تابع یک نگاشت است."),
                       _chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "اسید چیست؟")
    assert [s["chunk_id"] for s in out["sources"]] == ["c1"]   # ریاضی excluded


# ---- streaming + roadmap suggestion -----------------------------------------
def test_generate_reply_returns_roadmap_fields():
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش است.")])
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "اسید چیست؟")
    # deterministic-fallback normalize (qn chat throws) -> not worthy, empty title
    assert out["roadmap_worthy"] is False
    assert out["roadmap_title"] == ""


def test_generate_reply_stream_grounded(monkeypatch):
    monkeypatch.setattr(qn_mod, "chat",
        lambda *a, **k: '{"corrected_query":"موازنه","roadmap_worthy":true,"roadmap_title":"موازنه"}')
    monkeypatch.setattr(retrieve_mod, "chat_stream",
        lambda messages, *a, **k: iter(["پاسخ ", "کتابی"]))
    store = FakeStore([_chunk("c1", "شیمی", "موازنه یعنی برابری اتم‌ها.")])
    svc = TutorRagService(store=store)
    meta, deltas = svc.generate_reply_stream("شیمی", "موازنه رو بهم درس بده")
    assert meta["grounding_status"] == "grounded"
    assert meta["roadmap_worthy"] is True and meta["roadmap_title"] == "موازنه"
    assert meta["sources"] and meta["sources"][0]["chunk_id"] == "c1"
    assert "".join(deltas) == "پاسخ کتابی"


def test_generate_reply_stream_insufficient():
    store = FakeStore([])
    svc = TutorRagService(store=store)
    meta, deltas = svc.generate_reply_stream("شیمی", "چیز نامربوط")
    assert meta["grounding_status"] == "insufficient"
    assert meta["roadmap_worthy"] is False
    assert "شیمی" in "".join(deltas)
