#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG-004 in retrieval: the official book first, the guide only fills gaps.

Before this, tutor retrieval ignored `source_kind`/`is_official` entirely, and
the supplementary guides outnumber the official books ~4:1 in فارسی ۲/۳ (662 vs
175, 708 vs 181) and ~3:1 in ریاضی ۳ (894 vs 303) — so most answers in those
books were built from the guide. A pre-rerank score nudge cannot fix that: the
reranker re-sorts by relevance and erases it. The preference is therefore applied
AFTER reranking, on the shortlist.
"""
import pytest

import ai.rag.retrieve as retrieve_mod
from ai.rag.retrieve import retrieve_multi


class Store:
    def __init__(self, hits):
        self._hits = hits

    def query(self, vector, k=20, where=None):
        return [dict(h) for h in self._hits[:k]]


def _hit(cid, score, kind="official_textbook", grade="11"):
    return {"payload": {"id": cid, "subject": "فارسی", "book": "فارسی ۲",
                        "grade": grade, "chapter": "3", "page_start": 40,
                        "type": "main_text", "source_kind": kind,
                        "is_official": kind == "official_textbook",
                        "normalized_text": f"متن آموزشی {cid} " * 30},
            "score": score}


@pytest.fixture(autouse=True)
def _providers(monkeypatch):
    monkeypatch.setattr(retrieve_mod, "embed_texts", lambda texts, *a, **k: [[0.0]] * len(texts))
    # identity rerank: input order == relevance order
    monkeypatch.setattr(retrieve_mod, "rerank",
                        lambda q, docs: [{"index": i, "document": d, "score": 0.9 - i * 0.01}
                                         for i, d in enumerate(docs)])
    monkeypatch.setattr(retrieve_mod, "MMR_DISABLED", True)
    monkeypatch.setattr(retrieve_mod, "BM25_DISABLED", True)


def _ids(hits):
    return [h["payload"]["id"] for h in hits]


def test_enough_official_evidence_keeps_the_guide_out():
    store = Store([_hit("g1", .95, "supplementary"), _hit("g2", .94, "supplementary"),
                   _hit("o1", .90), _hit("o2", .89), _hit("o3", .88)])
    hits = retrieve_multi(["q"], store, "q", n_dense=20, k=3)
    assert _ids(hits) == ["o1", "o2", "o3"]


def test_the_guide_fills_only_the_gap_and_comes_after():
    store = Store([_hit("g1", .95, "supplementary"), _hit("g2", .94, "supplementary"),
                   _hit("o1", .90)])
    hits = retrieve_multi(["q"], store, "q", n_dense=20, k=3)
    assert _ids(hits) == ["o1", "g1", "g2"]


def test_a_guide_only_pool_is_still_answered():
    """ریاضی ۳ has chapters only the guide covers; those questions must not go dark."""
    store = Store([_hit("g1", .95, "supplementary"), _hit("g2", .94, "supplementary")])
    hits = retrieve_multi(["q"], store, "q", n_dense=20, k=3)
    assert _ids(hits) == ["g1", "g2"]


def test_the_preference_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(retrieve_mod, "OFFICIAL_FIRST", False)
    store = Store([_hit("g1", .95, "supplementary"), _hit("o1", .90), _hit("o2", .89)])
    hits = retrieve_multi(["q"], store, "q", n_dense=20, k=2)
    assert _ids(hits) == ["g1", "o1"]


# ---- RAG-003: the learner's own grade leads -------------------------------
def test_own_grade_sources_come_first_without_dropping_earlier_grades():
    """A grade-12 learner asking «مول چیه» needs the grade-10 definition; it stays
    in the answer, it just does not lead it."""
    store = Store([_hit("g10", .95, grade="10"), _hit("g12a", .90, grade="12"),
                   _hit("g12b", .80, grade="12")])
    hits = retrieve_multi(["q"], store, "q", n_dense=20, k=3, prefer_grade="12")
    assert _ids(hits) == ["g12a", "g12b", "g10"]


def test_no_preferred_grade_keeps_relevance_order():
    store = Store([_hit("g10", .95, grade="10"), _hit("g12", .90, grade="12")])
    hits = retrieve_multi(["q"], store, "q", n_dense=20, k=2)
    assert _ids(hits) == ["g10", "g12"]
