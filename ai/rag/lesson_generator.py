#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generate_roadmap_item_lesson — stateless, textbook-grounded lesson generator.

Pure input -> output. It does NOT retrieve, store, rerank, or manage sessions; the
backend provides rag_context.chunks. The LLM is NOT the source of truth: every
educational claim must be grounded in rag_context.chunks. No invented facts/pages.

Public API:
    generate_lesson(payload: dict) -> dict      # returns the lesson JSON
"""
import re, json
from ai.rag.clients import chat, RateLimitError
from ai.common.logging import get_logger, step
from ai.config import get_prompt

log = get_logger("ai.rag.lesson_generator")

# Prompt text lives in ai/config/prompts.yaml (lesson_generator.system /
# lesson_generator.schema_hint) so it can be edited without touching this file.
SYS = get_prompt("lesson_generator.system")
SCHEMA_HINT = get_prompt("lesson_generator.schema_hint")

def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)

def _insufficient(item_id, item):
    """Deterministic response when the backend gave us no usable context."""
    rt = (item or {}).get("rag_task", {})
    return {
        "type": "textbook_lesson_from_roadmap_item",
        "roadmap_item_id": item_id,
        "title": (item or {}).get("header", ""),
        "student_level": "beginner",
        "short_intro": "",
        "lesson_steps": [{"step_number": 1, "header": "زمینه کافی نیست",
                          "explanation": "محتوای کتابی کافی برای این بخش در دسترس نیست.",
                          "source_chunk_ids": []}],
        "formula_box": None, "worked_example": None, "common_mistakes": [],
        "quick_check": None, "sources": [], "evidence_map": [],
        "next_action": {"label": "تلاش دوباره با محتوای بیشتر", "next_roadmap_item_id": None},
        "context_status": "insufficient",
        "grounding_status": "not_enough_rag_context",
        "rag_context_request": {
            "reason": "no_relevant_chunks",
            "suggested_filters": rt.get("filters", {}),
        },
        "suggested_retrieval_queries": rt.get("retrieval_queries", []),
    }

def generate_lesson(payload: dict) -> dict:
    """payload = {role, user_request, selected_book, selected_grade,
                  roadmap_item, rag_context:{retrieval_status, ..., chunks:[...]}}"""
    item = payload.get("roadmap_item", {}) or {}
    item_id = item.get("id", "")
    rag = payload.get("rag_context", {}) or {}
    chunks = rag.get("chunks") or []

    # guard: backend signalled nothing usable -> deterministic insufficient
    if rag.get("retrieval_status") == "insufficient" or not chunks:
        log.info("generate_lesson item=%s -> insufficient (no usable chunks)", item_id)
        return _insufficient(item_id, item)

    user = (SCHEMA_HINT + "\n\nورودی:\n" +
            json.dumps(payload, ensure_ascii=False))
    # complete-coverage budget: the backend injects payload["max_tokens"]
    # (settings.ROADMAP_LESSON_MAX_TOKENS); default stays generous so a lesson can
    # fully teach the node's topic rather than emit a short summary.
    max_tokens = int(payload.get("max_tokens") or 35000)
    data = None
    with step("generate_lesson", log, item=item_id, chunks=len(chunks), max_tokens=max_tokens):
        for attempt in range(2):                        # one retry on parse failure
            try:
                data = _extract_json(chat([{"role": "system", "content": SYS},
                                           {"role": "user", "content": user}],
                                          max_tokens=max_tokens, temperature=0.2))
                break
            except RateLimitError:
                # rate limit won't clear on an immediate retry -> surface it as an
                # error (the backend maps it to a clear 429 message in the UI)
                log.warning("generate_lesson item=%s: LLM rate-limited (429)", item_id)
                raise
            except Exception as e:
                log.warning("generate_lesson attempt %d failed: %s: %s",
                            attempt + 1, type(e).__name__, e)
                continue
    if data is None:
        log.error("generate_lesson item=%s: generation failed after retries", item_id)
        out = _insufficient(item_id, item)
        out["grounding_status"] = "not_enough_rag_context"
        out["rag_context_request"] = {"reason": "generation_failed_retry"}
        return out

    # minimal schema guarantees + never let it cite pages we didn't pass in
    valid_ids = {c.get("chunk_id") for c in chunks}
    data.setdefault("type", "textbook_lesson_from_roadmap_item")
    data.setdefault("roadmap_item_id", item_id)
    data.setdefault("lesson_steps", [])
    for st in data["lesson_steps"]:
        st["source_chunk_ids"] = [i for i in st.get("source_chunk_ids", [])
                                  if i in valid_ids]
    data.setdefault("context_status", "partial")
    data.setdefault("grounding_status", "partially_grounded")
    return data

if __name__ == "__main__":
    import sys
    print(json.dumps(generate_lesson(json.load(sys.stdin)), ensure_ascii=False, indent=2))
