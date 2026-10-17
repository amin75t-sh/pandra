#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jev as the retrieval reranker (RAG_RERANKER=jev).

Jev answers one noul (yes/no) question per passage in a single Decisions API
call and returns a calibrated yes-probability for each. These tests pin the
request shape, the ordering by probability, and that any Jev failure degrades
to the cross-encoder instead of failing the turn.
"""
import pytest

import ai.rag.clients as clients_mod
import ai.rag.retrieve as retrieve_mod


def _answers(probs):
    return {f"p{i}": {"type": "noul", "noul": p} for i, p in enumerate(probs)}


@pytest.fixture
def jev_selected(monkeypatch):
    monkeypatch.setattr(retrieve_mod, "RERANKER", "jev")
    cross_calls = []

    def cross(query, docs):
        cross_calls.append(list(docs))
        return [{"index": i, "document": d, "score": 1.0 - i * 1e-6}
                for i, d in enumerate(docs)]
    monkeypatch.setattr(retrieve_mod, "rerank", cross)
    return cross_calls


def test_jev_orders_passages_by_probability(monkeypatch, jev_selected):
    sent = {}

    def decide(state, questions):
        sent["state"], sent["questions"] = state, questions
        return _answers([0.10, 0.92, 0.55])
    monkeypatch.setattr(retrieve_mod, "decide", decide)

    ranked = retrieve_mod._rank_docs("ضداسید چیست؟", ["الف", "ب", "ج"])

    assert [r["index"] for r in ranked] == [1, 2, 0]
    assert [r["score"] for r in ranked] == [0.92, 0.55, 0.10]
    assert sent["state"] == {"query": "ضداسید چیست؟",
                             "passages": {"p0": "الف", "p1": "ب", "p2": "ج"}}
    # one noul per passage, and the instructions name the passage they ask about
    # (question keys are not shown to the model)
    assert set(sent["questions"]) == {"p0", "p1", "p2"}
    assert all(q["type"] == "noul" for q in sent["questions"].values())
    assert "p1" in sent["questions"]["p1"]["instructions"]
    assert jev_selected == []  # cross-encoder never consulted


def test_jev_sees_truncated_openings_and_cap(monkeypatch, jev_selected):
    seen = {}

    def decide(state, questions):
        seen["passages"] = state["passages"]
        return _answers([0.5] * len(state["passages"]))
    monkeypatch.setattr(retrieve_mod, "decide", decide)
    monkeypatch.setattr(retrieve_mod, "JEV_MAX_DOCS", 3)
    monkeypatch.setattr(retrieve_mod, "JEV_DOC_CHARS", 4)

    ranked = retrieve_mod._rank_docs("q", ["۱۲۳۴۵۶", "x", "y", "z", "w"])

    assert list(seen["passages"].values()) == ["۱۲۳۴", "x", "y"]
    assert len(ranked) == 3
    # ties keep the fused order
    assert [r["index"] for r in ranked] == [0, 1, 2]
    assert ranked[0]["document"] == "۱۲۳۴۵۶"  # full text travels on, not the excerpt


@pytest.mark.parametrize("failure", [
    RuntimeError("JEV_API_KEY is not set"),
    ValueError("jev: response has no answers"),
])
def test_jev_failure_falls_back_to_cross_encoder(monkeypatch, jev_selected, failure):
    def decide(state, questions):
        raise failure
    monkeypatch.setattr(retrieve_mod, "decide", decide)

    ranked = retrieve_mod._rank_docs("q", ["a", "b"])

    assert jev_selected == [["a", "b"]]
    assert [r["index"] for r in ranked] == [0, 1]


def test_missing_answer_for_a_passage_falls_back(monkeypatch, jev_selected):
    monkeypatch.setattr(retrieve_mod, "decide",
                        lambda state, questions: {"p0": {"type": "noul", "noul": 0.9}})

    retrieve_mod._rank_docs("q", ["a", "b"])

    assert jev_selected == [["a", "b"]]


def test_llm_selected_never_calls_jev(monkeypatch, jev_selected):
    monkeypatch.setattr(retrieve_mod, "RERANKER", "llm")
    monkeypatch.setattr(retrieve_mod, "decide",
                        lambda *a: pytest.fail("jev called with RERANKER=llm"))
    monkeypatch.setattr(retrieve_mod, "_llm_rerank",
                        lambda q, docs: [{"index": 1, "document": docs[1], "score": 1.0},
                                         {"index": 0, "document": docs[0], "score": 0.5}])

    ranked = retrieve_mod._rank_docs("q", ["a", "b"])

    assert [r["index"] for r in ranked] == [1, 0]


def test_decide_posts_the_decisions_request(monkeypatch):
    posted = {}

    def post(url, payload, timeout=120, headers=None, proxy=None, attempts=None):
        posted.update(url=url, payload=payload, headers=headers, proxy=proxy)
        return {"answers": _answers([0.7])}
    monkeypatch.setattr(clients_mod, "_post", post)
    monkeypatch.setattr(clients_mod, "JEV", clients_mod.JEV._replace(
        api_key="k", proxy="http://proxy:8080"))

    out = clients_mod.decide({"query": "q"}, {"p0": {"type": "noul"}})

    assert out == _answers([0.7])
    assert posted["url"] == clients_mod.JEV.url
    assert posted["payload"] == {"model": clients_mod.JEV_MODEL, "state": {"query": "q"},
                                 "questions": {"p0": {"type": "noul"}}}
    assert posted["headers"] == {"Authorization": "Bearer k"}
    assert posted["proxy"] == "http://proxy:8080"


def test_decide_without_key_raises(monkeypatch):
    monkeypatch.setattr(clients_mod, "JEV", clients_mod.JEV._replace(api_key=None))
    monkeypatch.setattr(clients_mod, "_post",
                        lambda *a, **k: pytest.fail("posted without a key"))
    with pytest.raises(RuntimeError):
        clients_mod.decide({}, {})

