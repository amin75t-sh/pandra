#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turn router for the Primary V2 tutor — model-classified, like V1's
``ai/rag/intent_router``.

There is deliberately NO word list of greetings or follow-ups: a child can
type anything («سلام عزیزممممم», «یه چیزی بگو», a joke, a real question), so a
small LLM call decides where the turn belongs, given the chat history:

  rag_question     a real textbook question -> primary retrieval + grounded answer
  followup         continues the previous answer -> direct reply from history
  unrelated        greeting / chitchat / anything not from the book -> warm guard reply
  off_subject      a real question for another school subject -> guard reply
  quiz_request     «از من سؤال بپرس» -> one MCQ from the last answer's sources
  roadmap_request  explicit «درسنامه بساز» -> guard reply

Determinism mirrors V1: an empty message is ``rag_question`` without a call; a
router failure on the FIRST message falls back to ``rag_question`` (the message
is standalone by definition); a router failure WITH history raises
``PlannerUnavailable`` so a follow-up is never silently searched as a
standalone question.
"""
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from ai.rag.clients import chat

log = logging.getLogger("ai.primary.intent")

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "intent_router.yaml"

RAG_QUESTION = "rag_question"
FOLLOWUP = "followup"
QUIZ_REQUEST = "quiz_request"
UNRELATED = "unrelated"
OFF_SUBJECT = "off_subject"
ROADMAP_REQUEST = "roadmap_request"
BOOK_OVERVIEW = "book_overview"

INTENTS = (RAG_QUESTION, FOLLOWUP, QUIZ_REQUEST, UNRELATED, OFF_SUBJECT,
           ROADMAP_REQUEST, BOOK_OVERVIEW)
_SOURCE_KINDS = ("book", "chapter", "lesson", "topic")
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_DEFAULT_PROMPT = {
    "version": "primary_intent_router_v1",
    "system": (
        "تو برنامه‌ریز نوبت یک دستیار آموزشی دبستان هستی. برای پیام دانش‌آموز یک "
        "برنامهٔ ساختاریافته با intent و اسلات‌ها بساز و فقط JSON بده. intentها: "
        "rag_question، followup، quiz_request، book_overview، roadmap_request، "
        "off_subject، unrelated.\n"
    ),
    "schema_hint": (
        "خروجی دقیقاً این ساختار را داشته باشد:\n"
        '{"intent":"rag_question|followup|quiz_request|book_overview|roadmap_request|off_subject|unrelated",'
        '"standalone_query":"","topic":"","source_kind":"book|chapter|lesson|topic|",'
        '"source_number":null,"range_from":null,"range_to":null,"count":null,'
        '"detected_subject":"","difficulty":"","answer_style":"",'
        '"reason":""}\n'
    ),
}


class PlannerUnavailable(RuntimeError):
    """The router could not classify a message that has conversation history.

    With history the message is often a follow-up whose meaning lives in the
    previous turns; searching the book for its literal words finds nothing or
    the wrong topic. A router failure must look like one instead of becoming a
    silent ``rag_question``.
    """

    USER_MESSAGE = "سیستم شلوغ است، لطفاً دوباره تلاش کنید."

    def __init__(self, detail: str = ""):
        super().__init__(f"primary turn router unavailable: {detail}" if detail
                         else "primary turn router unavailable")
        self.user_message = self.USER_MESSAGE


@lru_cache(maxsize=1)
def _load_prompt() -> Dict:
    path = Path(PROMPT_PATH)
    if path.exists():
        try:
            import yaml
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("system") and data.get("schema_hint"):
                return data
        except Exception:  # noqa: BLE001
            log.exception("primary intent router: prompt yaml failed to load")
    return _DEFAULT_PROMPT


def _extract_json(s: str) -> dict:
    s = (s or "").strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


def _payload(message, history, subject, grade, book):
    return {
        "subject": subject or "",
        "grade": grade or "",
        "book": book or "",
        "new_message": message,
        "history": list(history or []),
    }


def _classify_llm(message, history, subject=None, grade=None, book=None, notes=None):
    prompt = _load_prompt()
    user = prompt["schema_hint"]
    note_lines = [str(n).strip() for n in (notes or []) if str(n).strip()]
    if note_lines:
        user += ("\n\nیادداشت‌های بخش‌های قبلی همین گفتگو:\n"
                 + "\n".join(f"- {line}" for line in note_lines))
    user += "\n\nورودی:\n" + json.dumps(
        _payload(message, history, subject, grade, book), ensure_ascii=False)
    return _extract_json(chat(
        [{"role": "system", "content": prompt["system"]},
         {"role": "user", "content": user}],
        max_tokens=500, temperature=0.0))


def _int_value(value):
    """Any integer the model sent, incl. Persian digits; booleans are not ints."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    text = str(value).translate(_FA_DIGITS).strip()
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _positive(value):
    number = _int_value(value)
    return number if number is not None and number > 0 else None


def _plan_defaults(intent, standalone, reason="") -> Dict:
    return {
        "intent": intent, "standalone_query": standalone, "reason": reason,
        "topic": "", "source_kind": "", "source_number": None,
        "range_from": None, "range_to": None, "count": None,
        "difficulty": "", "answer_style": "",
    }


def _fallback(message, reason="router_fallback") -> Dict:
    return _plan_defaults(RAG_QUESTION, message, reason)


def _ground(data: dict, message: str) -> Dict:
    """Re-ground the model's Turn Plan against a known-good shape. An unknown
    or missing intent falls back to rag_question with the original message."""
    intent = str(data.get("intent") or "").strip()
    if intent not in INTENTS:
        return _fallback(message, "router_unknown_intent_fallback")
    standalone = str(data.get("standalone_query") or "").strip() or message
    out = _plan_defaults(intent, standalone,
                         str(data.get("reason") or "").strip())
    out["topic"] = str(data.get("topic") or "").strip()
    kind = str(data.get("source_kind") or "").strip().lower()
    out["source_kind"] = kind if kind in _SOURCE_KINDS else ""
    out["source_number"] = _positive(data.get("source_number"))
    out["range_from"] = _positive(data.get("range_from"))
    out["range_to"] = _positive(data.get("range_to"))
    if out["range_from"] and not out["range_to"]:
        out["range_to"] = out["range_from"]
    if out["range_to"] and not out["range_from"]:
        out["range_from"] = out["range_to"]
    if (out["range_from"] and out["range_to"]
            and out["range_from"] > out["range_to"]):
        out["range_from"], out["range_to"] = out["range_to"], out["range_from"]
    if intent == OFF_SUBJECT:
        out["detected_subject"] = str(data.get("detected_subject") or "").strip()
    if intent == ROADMAP_REQUEST:
        out["topic"] = out["topic"] or standalone or message
    if intent == QUIZ_REQUEST:
        out["difficulty"] = ("hard"
                             if str(data.get("difficulty") or "").strip() == "hard"
                             else "medium")
        count = _int_value(data.get("count"))
        if count is not None:
            out["count"] = max(1, min(5, count))
    if intent == RAG_QUESTION:
        style = str(data.get("answer_style") or "").strip().lower()
        # A missing/garbled style defaults to plain chat: a simple answer beats
        # a step-by-step card unless the router explicitly asked for steps.
        out["answer_style"] = style if style in ("chat", "steps") else "chat"
    if intent == BOOK_OVERVIEW:
        if out["source_kind"] not in ("book", "chapter", "lesson"):
            out["source_kind"] = "book"
        if out["source_kind"] == "book":
            out["source_number"] = None
            out["range_from"] = None
            out["range_to"] = None
        if not out["topic"]:
            out["topic"] = standalone
    return out


def classify(message: str, history: Optional[List[Dict]] = None,
             subject: Optional[str] = None, grade: Optional[str] = None,
             book: Optional[str] = None,
             notes: Optional[List[str]] = None) -> Dict:
    """Classify one primary tutor message with the chat model.

    Returns {"intent", "standalone_query", "reason", ...}. Raises
    ``PlannerUnavailable`` when the router fails on a message that has history.
    """
    message = (message or "").strip()
    if not message:
        return _fallback(message, "empty_message")
    history = list(history or [])
    data = None
    for attempt in range(2):
        try:
            data = _classify_llm(message, history, subject=subject, grade=grade,
                                 book=book, notes=notes)
            break
        except Exception as e:  # noqa: BLE001 -- intentional broad fallback
            log.warning("primary intent attempt %d failed: %s: %s",
                        attempt + 1, type(e).__name__, e)
    if not isinstance(data, dict):
        if history:
            raise PlannerUnavailable("no usable router output after 2 attempts")
        return _fallback(message, "router_output_unavailable")
    return _ground(data, message)
