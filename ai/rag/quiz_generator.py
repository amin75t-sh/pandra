#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""generate_roadmap_item_quiz — stateless, textbook-grounded MCQ quiz generator.

Same contract as ai.rag.lesson_generator: pure input->output, deepseek via chat(),
every question grounded ONLY in rag_context.chunks. No invented facts/pages.

Public API:
    generate_quiz(payload: dict) -> dict      # returns the quiz JSON
"""
import re, json
from ai.rag.clients import chat
from ai.common.logging import get_logger
from ai.config import get_prompt

log = get_logger("ai.rag.quiz_generator")

# Prompt text lives in ai/config/prompts.yaml (quiz_generator.system /
# quiz_generator.schema_hint) so it can be edited without touching this file.
SYS = get_prompt("quiz_generator.system")
_SCHEMA_HINT = get_prompt("quiz_generator.schema_hint")


def _extract_json(text: str) -> dict:
    """Parse the leading JSON object, tolerating markdown fences / SSE suffixes."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?", "", t).strip()
    obj, _ = json.JSONDecoder().raw_decode(t)
    return obj


def generate_quiz(payload: dict) -> dict:
    n = int(payload.get("num_questions", 5))
    user = {
        "option": "generate_roadmap_item_quiz",
        "num_questions": n,
        "role": payload.get("role"),
        "user_request": payload.get("user_request"),
        "selected_book": payload.get("selected_book"),
        "selected_grade": payload.get("selected_grade"),
        "roadmap_item": payload.get("roadmap_item"),
        "rag_context": payload.get("rag_context"),
        "output_schema": _SCHEMA_HINT,
    }
    messages = [
        {"role": "system", "content": SYS},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]
    raw = chat(messages, max_tokens=int(payload.get("max_tokens", 4000)),
               temperature=0.2, stream=False)
    quiz = _extract_json(raw)
    quiz.setdefault("type", "roadmap_item_quiz")
    quiz.setdefault("questions", [])
    quiz.setdefault("context_status", "insufficient")
    quiz.setdefault("grounding_status", "not_enough_rag_context")
    quiz.setdefault("suggested_retrieval_queries", [])
    log.info("quiz generated: %d questions status=%s",
             len(quiz["questions"]), quiz["grounding_status"])
    return quiz
