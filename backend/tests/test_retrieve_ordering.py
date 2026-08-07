#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for retrieve_multi's candidate ordering.

The tutor sends several expanded queries ("مثلثات", "توابع مثلثاتی", ...) into
one retrieval pass. retrieve_multi used to union them into a dict and hand
`list(pool.values())` to rerank() — insertion order, never similarity order. With
RERANK_DISABLED=1 (rerank() = identity passthrough) the top-K was therefore always
query #1's hits, and every other query was embedded, searched, then discarded.
A real «مثلثات» dump showed the LLM getting هندسه chunks while the trigonometry
chapter sat unused in the pool at a higher score.

These tests pin both halves of the fix: dedup keeps the BEST score across queries,
and the union is ordered by score before ranking.
"""
import pytest

import ai.rag.retrieve as retrieve_mod
from ai.rag.retrieve import retrieve_multi


class PerQueryStore:
    """Fake store that returns a different result set per query vector.

    `embed_texts` is stubbed to encode the query's position as its vector, so
    `results[i]` is what query i retrieves.
    """
    def __init__(self, results):
        self._results = results

    def query(self, vector, k=20, where=None):
        return [dict(c) for c in self._results[int(vector[0])][:k]]


def _hit(cid, score, chapter="4"):
    # real chunks run ~665 chars at the median; anything under
    # retrieve.MIN_CHUNK_CHARS is dropped as a TOC/figure crumb
    return {"payload": {"id": cid, "subject": "ریاضی", "book": "ریاضی ۲",
                        "grade": "11", "chapter": chapter, "page_start": 79,
                        "type": "main_text",
                        "normalized_text": f"متن آموزشی {cid} " * 30},
            "score": score}


@pytest.fixture(autouse=True)
def _mock_providers(monkeypatch):
    # one vector per query; its single value is the query's index
    monkeypatch.setattr(retrieve_mod, "embed_texts",
                        lambda texts, *a, **k: [[float(i)] for i in range(len(texts))])
    # identity passthrough — exactly what clients.rerank() does when
    # RERANK_DISABLED is set, which is the configuration that exposed the bug
    monkeypatch.setattr(retrieve_mod, "rerank",
                        lambda query, docs: [{"index": i, "document": d,
                                              "score": 1.0 - i * 1e-6}
                                             for i, d in enumerate(docs)])
    yield


def test_best_scoring_chunk_wins_even_when_a_later_query_finds_it():
    """The real «مثلثات» failure: query #1 returns mediocre hits, a later expanded
    query returns the best chunk — which must still reach the top-K."""
    store = PerQueryStore([
        [_hit("geo1", 0.58, chapter="2"), _hit("geo2", 0.57, chapter="2")],
        [_hit("trig1", 0.65), _hit("trig2", 0.62)],
    ])
    hits = retrieve_multi(["مثلثات", "توابع مثلثاتی"], store,
                          rerank_query="مثلثات", n_dense=20, k=2)
    assert [h["payload"]["id"] for h in hits] == ["trig1", "trig2"]


def test_candidates_are_ordered_by_similarity():
    store = PerQueryStore([
        [_hit("a", 0.40), _hit("b", 0.90)],
        [_hit("c", 0.70), _hit("d", 0.10)],
    ])
    hits = retrieve_multi(["q1", "q2"], store, rerank_query="q", n_dense=20, k=4)
    assert [h["payload"]["id"] for h in hits] == ["b", "c", "a", "d"]


def test_duplicate_chunk_keeps_its_best_score():
    """A chunk found by two queries used to keep whichever score came last, so a
    strong hit could be demoted by a weaker query that also matched it."""
    store = PerQueryStore([
        [_hit("shared", 0.80)],
        [_hit("other", 0.60), _hit("shared", 0.20)],
    ])
    hits = retrieve_multi(["q1", "q2"], store, rerank_query="q", n_dense=20, k=2)
    assert [h["payload"]["id"] for h in hits] == ["shared", "other"]
    assert hits[0]["score"] == 0.80


def test_no_candidates_returns_empty():
    hits = retrieve_multi(["q1"], PerQueryStore([[]]), rerank_query="q", k=5)
    assert hits == []
