#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Intent router for the tutor chat.

Given the student's NEW message and the recent conversation history, decide
whether the message is a STANDALONE question (route to RAG, grounded in the
textbook corpus) or a FOLLOW-UP / chitchat (answer directly from history, skip
retrieval). It never retrieves and never answers; it only classifies intent and,
for the RAG path, produces a STANDALONE rewrite of the message so retrieval can
match textbook chunks (e.g. "خیلی ساده توضیح بده" -> "استوکیومتری را خیلی ساده
توضیح بده").

Design:
  * With NO history the message is trivially standalone -> ``rag_question`` is
    returned DETERMINISTICALLY with no model call. This keeps the first turn of
    every session free of the router's extra LLM round-trip and never regresses
    the existing single-turn Q->A behaviour.
  * With history, the chat LLM classifies intent + rewrites the message into a
    standalone Persian query, returning strict JSON. The result is then
    re-grounded deterministically: an unknown/missing intent falls back to
    ``rag_question`` with the original message, so a malformed model output can
    never break the tutor (worst case = today's behaviour).

Public API:
    classify(message, history=None, subject=None) -> dict
        # {"intent": "rag_question"|"followup", "standalone_query": str, "reason": str}

Usage:
    python3 -m ai.rag.intent_router "خیلی ساده توضیح بده" \
        --history '[{"role":"user","content":"استوکیومتری چیه؟"}, \
                    {"role":"assistant","content":"استوکیومتری = ..."}]' --subject شیمی
"""
import re
import json
import sys
from typing import List, Optional, Dict

from ai.rag.clients import chat
from ai.common.logging import get_logger, step

log = get_logger("ai.rag.intent_router")

# Intents. Bare string literals, mirroring subject_router's convention (no Enum).
RAG_QUESTION = "rag_question"   # substantive question -> retrieve from corpus
FOLLOWUP = "followup"           # follow-up / chitchat / meta -> direct reply, no RAG


def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


# ---------- LLM prompt ------------------------------------------------------
SYS = """تو «مسیریاب نیت» یک دستیار آموزشی فارسی هستی.
وظیفه‌ات این است که برای پیام جدیدِ دانش‌آموز، با توجه به تاریخچهٔ گفت‌وگو، یکی از دو تصمیم زیر را بگیری:

- intent = "rag_question": پیام یک پرسش یا درخواست مستقل است که نیاز به جست‌وجو در کتاب درسی دارد
  (مثلاً «استوکیومتری چیه؟»، «فرمول باز آرنیوس رو بنویس»، «یک تمرین از فصل اسید و باز بده»).
- intent = "followup": پیام یک پیگیری، درخواست ساده‌سازی، یا گفت‌وگوی کوتاه است که فقط با توجه به
  پیام‌های قبلی معنا دارد و نباید در کتاب جست‌وجو شود
  (مثلاً «خیلی ساده توضیح بده»، «یک مثال حل‌شده نشانم بده»، «مرسی»، «بازم؟»، « منظورت چیه؟»).

همچنین، اگر intent = "rag_question" است و پیام به تنهایی مستقل نیست (مثلاً فقط «یک مثال بده»)،
آن را به یک پرسش مستقل فارسی بازنویسی کن تا بتوان در کتاب جست‌وگو کرد. اگر پیام از قبل مستقل است،
standalone_query را همان پیام اصلی قرار بده.

قواعد:
1) فقط یک intent از بین "rag_question" و "followup" برگردان.
2) standalone_query را همیشه پر کن (حتی برای followup، می‌توانی همان پیام اصلی را بگذاری).
3) دلیل کوتاه خودت را در reason بنویس.
4) فقط JSON معتبر مطابق دقیقاً همین اسکیمای خروجی بده. هیچ متن یا markdown خارج از JSON نیاور."""

SCHEMA_HINT = """خروجی دقیقاً این ساختار را داشته باشد:
{"intent":"rag_question|followup","standalone_query":"","reason":""}"""


def _payload(message, history, subject):
    return {
        "subject": subject,
        "new_message": message,
        "history": history or [],
    }


def _classify_llm(message, history, subject):
    """One classification attempt via the chat LLM. Raises on any failure."""
    user = SCHEMA_HINT + "\n\nورودی:\n" + json.dumps(
        _payload(message, history, subject), ensure_ascii=False)
    return _extract_json(chat(
        [{"role": "system", "content": SYS}, {"role": "user", "content": user}],
        max_tokens=200, temperature=0.0))


def _ground(data, message):
    """Re-ground the model's decision against a known-good shape. An unknown or
    missing intent falls back to ``rag_question`` with the original message, so a
    malformed LLM output never breaks the tutor — worst case is today's
    behaviour (always retrieve on the literal message)."""
    intent = (data.get("intent") or "").strip()
    if intent not in (RAG_QUESTION, FOLLOWUP):
        return {"intent": RAG_QUESTION, "standalone_query": message,
                "reason": "router_unknown_intent_fallback"}
    standalone = (str(data.get("standalone_query") or "")).strip() or message
    reason = (str(data.get("reason") or "")).strip()
    return {"intent": intent, "standalone_query": standalone, "reason": reason}


# ---------- public API ------------------------------------------------------
def classify(message: str, history: Optional[List[Dict]] = None,
             subject: Optional[str] = None) -> Dict:
    """Classify the intent of `message` given `history`.

    Returns ``{"intent": "rag_question"|"followup",
               "standalone_query": str, "reason": str}``.

    Determinism guarantees:
      * empty/no history -> ``rag_question`` (no LLM call).
      * any failure (provider error, JSON parse error) -> ``rag_question`` with
        the original message, so the tutor never breaks and at worst behaves
        exactly as it does today."""
    message = (message or "").strip()
    if not message:
        return {"intent": RAG_QUESTION, "standalone_query": message,
                "reason": "empty_message"}

    history = list(history or [])
    # First turn of any session: the message is trivially standalone. Skip the
    # LLM call entirely (keeps the common path free of the router round-trip).
    if not history:
        return {"intent": RAG_QUESTION, "standalone_query": message,
                "reason": "no_history"}

    data = None
    with step("intent_router_llm", log, msg=(message or "")[:80],
              history=len(history)):
        for attempt in range(2):
            try:
                data = _classify_llm(message, history, subject)
                break
            except Exception as e:  # noqa: BLE001 -- intentional broad fallback
                log.warning("intent_router attempt %d failed: %s: %s",
                            attempt + 1, type(e).__name__, e)
    if not isinstance(data, dict):
        return {"intent": RAG_QUESTION, "standalone_query": message,
                "reason": "router_output_unavailable"}
    return _ground(data, message)


if __name__ == "__main__":
    args = sys.argv[1:]
    history: List[Dict] = []
    subject = None
    out = []
    i = 0
    while i < len(args):
        if args[i] == "--subject" and i + 1 < len(args):
            subject = args[i + 1]; i += 2
        elif args[i] == "--history" and i + 1 < len(args):
            try:
                history = json.loads(args[i + 1])
            except json.JSONDecodeError:
                history = []
            i += 2
        else:
            out.append(args[i]); i += 1
    msg = " ".join(out) or "خیلی ساده توضیح بده"
    print(json.dumps(classify(msg, history, subject), ensure_ascii=False, indent=2))
