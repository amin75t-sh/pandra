#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quiz grounding: sanitize drops ungrounded questions, validate rejects unknown ids."""
import pytest
from backend.app.validation import (
    validate_quiz_sources_against_rag_context, sanitize_quiz_grounding)

RC = {"chunks": [{"chunk_id": "c1"}, {"chunk_id": "c2"}]}


def test_sanitize_drops_ungrounded_questions_and_pins_id():
    quiz = {"questions": [
        {"question": "a", "options": ["1", "2", "3", "4"], "correct_index": 0, "source_chunk_ids": ["c1"]},
        {"question": "b", "options": ["1", "2", "3", "4"], "correct_index": 5, "source_chunk_ids": ["zzz"]},
    ]}
    out = sanitize_quiz_grounding(quiz, RC, "node-key")
    assert out["roadmap_item_id"] == "node-key"
    assert len(out["questions"]) == 1                 # ungrounded 2nd question dropped
    assert out["questions"][0]["source_chunk_ids"] == ["c1"]


def test_sanitize_clamps_out_of_range_correct_index():
    quiz = {"questions": [
        {"question": "a", "options": ["1", "2", "3", "4"], "correct_index": 9, "source_chunk_ids": ["c1"]},
    ]}
    out = sanitize_quiz_grounding(quiz, RC, "k")
    assert out["questions"][0]["correct_index"] == 0  # clamped into range


def test_validate_raises_on_unknown_chunk():
    quiz = {"questions": [{"question": "a", "options": ["1", "2", "3", "4"],
                           "correct_index": 0, "source_chunk_ids": ["nope"]}]}
    with pytest.raises(ValueError):
        validate_quiz_sources_against_rag_context(quiz, RC)


def test_quiz_output_schema_validates_clean_quiz():
    from backend.app.schemas.roadmaps import QuizOutput
    quiz = {
        "type": "roadmap_item_quiz", "roadmap_item_id": "k",
        "questions": [{"question": "a", "options": ["1", "2", "3", "4"],
                       "correct_index": 1, "explanation": "x", "difficulty": "easy",
                       "source_chunk_ids": ["c1"]}],
        "context_status": "sufficient", "grounding_status": "fully_grounded",
        "suggested_retrieval_queries": [],
    }
    model = QuizOutput.model_validate(quiz)
    assert model.questions[0].correct_index == 1
