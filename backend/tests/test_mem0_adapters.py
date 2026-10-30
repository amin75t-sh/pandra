#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mem0 must reach the AI providers only through ai/rag/clients.py."""
import pytest

pytest.importorskip("mem0")

from ai.rag import mem0_adapters
from ai.rag.mem0_adapters import ClientsEmbedder, ClientsLLM


def test_llm_answers_through_clients_chat(monkeypatch):
    seen = {}

    def fake_chat(messages, **kw):
        seen["messages"], seen["kw"] = messages, kw
        return '{"memory": []}'

    monkeypatch.setattr(mem0_adapters, "chat", fake_chat)
    out = ClientsLLM().generate_response(
        messages=[{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
        response_format={"type": "json_object"})
    assert out == '{"memory": []}'
    assert seen["messages"][1] == {"role": "user", "content": "u"}
    assert seen["kw"]["temperature"] == 0.0


def test_embedder_single_and_batch_go_through_embed_texts(monkeypatch):
    calls = []

    def fake_embed(texts, **_kw):
        calls.append(list(texts))
        return [[float(len(t))] for t in texts]

    monkeypatch.setattr(mem0_adapters, "embed_texts", fake_embed)
    emb = ClientsEmbedder()
    assert emb.embed("abc", "add") == [3.0]
    assert emb.embed_batch(["a", "bb"], "add") == [[1.0], [2.0]]
    assert calls == [["abc"], ["a", "bb"]]


def test_embedder_batch_of_nothing_makes_no_call(monkeypatch):
    monkeypatch.setattr(mem0_adapters, "embed_texts",
                        lambda texts, **kw: pytest.fail("no call expected"))
    assert ClientsEmbedder().embed_batch([], "add") == []


def test_llm_swaps_in_its_own_system_prompt(monkeypatch):
    seen = {}
    monkeypatch.setattr(mem0_adapters, "chat",
                        lambda messages, **kw: seen.setdefault("m", messages) and "{}")
    ClientsLLM(system_prompt="کوتاه").generate_response(
        messages=[{"role": "system", "content": "mem0's long prompt"},
                  {"role": "user", "content": "u"}])
    assert seen["m"] == [{"role": "system", "content": "کوتاه"},
                         {"role": "user", "content": "u"}]
