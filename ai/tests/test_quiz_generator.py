#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""generate_quiz — stateless, textbook-grounded MCQ generator (deepseek via chat).

We stub `chat` so the test needs no live LLM/network: it verifies JSON parsing,
grounding-field defaults, and tolerance of an SSE terminator suffix.
"""
import json
import ai.rag.quiz_generator as qg


def test_generate_quiz_parses_model_json(monkeypatch):
    fake = {
        "type": "roadmap_item_quiz",
        "questions": [{
            "question": "کدام؟", "options": ["الف", "ب", "پ", "ت"],
            "correct_index": 1, "explanation": "چون…", "difficulty": "easy",
            "source_chunk_ids": ["c1"],
        }],
        "context_status": "sufficient",
        "grounding_status": "fully_grounded",
        "suggested_retrieval_queries": [],
    }
    monkeypatch.setattr(qg, "chat", lambda *a, **k: json.dumps(fake, ensure_ascii=False))
    out = qg.generate_quiz({
        "roadmap_item": {"header": "موازنه"},
        "rag_context": {"retrieval_status": "sufficient",
                        "chunks": [{"chunk_id": "c1", "text": "…"}]},
        "num_questions": 1,
    })
    assert out["questions"][0]["correct_index"] == 1
    assert out["grounding_status"] == "fully_grounded"


def test_generate_quiz_tolerates_sse_terminator(monkeypatch):
    body = json.dumps({"type": "roadmap_item_quiz", "questions": [],
                       "context_status": "insufficient",
                       "grounding_status": "not_enough_rag_context",
                       "suggested_retrieval_queries": ["q1"]}, ensure_ascii=False)
    monkeypatch.setattr(qg, "chat", lambda *a, **k: body + "\ndata: [DONE]")
    out = qg.generate_quiz({"roadmap_item": {"header": "x"},
                            "rag_context": {"retrieval_status": "insufficient", "chunks": []}})
    assert out["questions"] == []


def test_generate_quiz_defaults_missing_grounding_fields(monkeypatch):
    # model returns a bare questions list with no status fields -> defaults applied
    monkeypatch.setattr(qg, "chat", lambda *a, **k: '{"questions": []}')
    out = qg.generate_quiz({"roadmap_item": {"header": "x"},
                            "rag_context": {"retrieval_status": "insufficient", "chunks": []}})
    assert out["type"] == "roadmap_item_quiz"
    assert out["grounding_status"] == "not_enough_rag_context"
    assert out["suggested_retrieval_queries"] == []
