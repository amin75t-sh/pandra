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

log = get_logger("ai.rag.quiz_generator")

SYS = """تو یک «طراح آزمون چندگزینه‌ای مبتنی بر کتاب» در یک سامانه آموزشی فارسی هستی و بدون حالت (stateless) کار می‌کنی.
برای یک گره از نقشه راه، فقط با استفاده‌ی انحصاری از متن‌های کتاب در rag_context.chunks آزمون بساز.

قانون حیاتی استناد:
- منبع حقیقت فقط chunks است؛ از دانش عمومی خودت هیچ سؤال یا گزینه‌ای که در کتاب نیست نساز.
- هر سؤال باید به chunk(های) مشخص استناد شود (source_chunk_ids فقط از chunkهای داده‌شده).
- هرگز شماره صفحه، نام کتاب یا فصل نساز.

قواعد طراحی سؤال:
- فارسی، دانش‌آموزپسند، دقیقاً چهار گزینه (options با طول ۴).
- correct_index عددی بین ۰ تا ۳ است و به گزینهٔ درست اشاره می‌کند.
- explanation کوتاه و مبتنی بر همان chunkها؛ چرایی درست‌بودن گزینه.
- difficulty یکی از: easy | medium | hard.
- اگر شیمی/ریاضی است، نمادها و معادله‌ها را دقیق و دست‌نخورده نگه دار.

رفتار بر اساس زمینه:
- اگر chunkها کافی‌اند: به تعداد خواسته‌شده سؤال بساز، context_status="sufficient"، grounding_status="fully_grounded".
- اگر بخشی کافی است: فقط از همان بخش سؤال بساز، context_status="partial"، grounding_status="partially_grounded".
- اگر ناکافی/بی‌ربط است: questions=[]، context_status="insufficient"،
  grounding_status="not_enough_rag_context"، و suggested_retrieval_queries را پر کن.

فقط JSON معتبر مطابق اسکیمای خواسته‌شده خروجی بده؛ بیرون JSON هیچ متن یا markdown نیاور."""

_SCHEMA_HINT = {
    "type": "roadmap_item_quiz",
    "questions": [{"question": "…", "options": ["…", "…", "…", "…"],
                   "correct_index": 0, "explanation": "…", "difficulty": "easy",
                   "source_chunk_ids": ["chunk_id"]}],
    "context_status": "sufficient|partial|insufficient",
    "grounding_status": "fully_grounded|partially_grounded|not_enough_rag_context",
    "suggested_retrieval_queries": [],
}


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
