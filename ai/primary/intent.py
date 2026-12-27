#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic turn router for the Primary V2 tutor.

The high-school tutor asks an LLM planner where a message belongs; the primary
tutor routes with plain rules so a greeting or a short follow-up never costs a
model round-trip and never reaches textbook retrieval:

  rag_question     a real question -> scoped primary retrieval + grounded answer
  followup         continues the previous answer -> direct reply from history
  unrelated        greeting / thanks / small talk -> warm guard reply, no RAG
  roadmap_request  explicit «درسنامه بساز» -> acknowledge, no RAG

An ambiguous message always falls through to `rag_question`: the worst case is
the previous behaviour (search the book), never a lost real question.
"""
import re
from typing import Dict, List, Optional

RAG_QUESTION = "rag_question"
FOLLOWUP = "followup"
UNRELATED = "unrelated"
ROADMAP_REQUEST = "roadmap_request"

_FA_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه",
                          "\u200c": " ", "أ": "ا", "إ": "ا"})
_TRAILING_PUNCT = " \t.،,?!؟:؛…"


def _fold(text) -> str:
    return " ".join(str(text or "").translate(_FA_FOLD).lower().split())


def _bare(text) -> str:
    return _fold(text).strip(_TRAILING_PUNCT)


# ---- greetings / small talk ------------------------------------------------
_GREET_WORDS = frozenset({
    "سلام", "سلامم", "درود", "خوبی", "خوبم", "خوبید", "خوبین", "چطوری",
    "چطورید", "چطورین", "صبح", "بخیر", "عصر", "شب", "ظهر", "وقت",
    "ممنون", "مرسی", "سپاس", "متشکرم", "دستت", "درد", "نکنه",
    "خداحافظ", "بای", "فعلا", "بعدا", "میبینمت",
})
_GREET_PHRASES = frozenset({
    "تو کی هستی", "کی هستی", "شما کی هستید", "اسمت چیه", "اسم تو چیه",
    "چیکار میتونی بکنی", "چیکار میتونی", "چه کارهایی میتونی", "چی بلدی",
    "چه کتابی داری", "چه پایه‌هایی داری", "چندم رو میخونی", "حالت چطوره",
    "حال شما چطوره", "چه خبر", "چه خبرا",
})
# Words that turn a greeting into a real question: «خوبی فصل اول کتابم چیه».
_QUESTION_WORDS = frozenset({
    "چیه", "چیست", "چیه؟", "چرا", "چطور", "چگونه", "کدام", "کجا", "کی", "چند",
    "چقدر", "یعنی", "توضیح", "بگو", "بده",
})
_LAST_QUESTION_ANSWERS = frozenset({
    "آره", "بله", "باشه", "نه", "خیر", "اوکی", "خب", "چرا",
})

# ---- follow-ups (only valid when the chat already has an assistant turn) ---
_FOLLOWUP_EXACT = frozenset({
    "ساده تر", "ساده ترش کن", "ساده تر بگو", "ساده تر توضیح بده",
    "بیشتر توضیح بده", "بیشتر بگو", "توضیح بیشتر", "کامل تر توضیح بده",
    "دوباره", "دوباره بگو", "دوباره توضیح بده", "تکرار کن",
    "ادامه بده", "ادامه", "مثال دیگه", "یه مثال دیگه", "یک مثال دیگه",
    "مثال دیگری", "مثال دیگه بزن", "یک مثال دیگه بزن", "یه مثال دیگه بزن",
    "نفهمیدم", "نگرفتم", "متوجه نشدم", "نمی فهمم", "نمیفهمم",
    "یعنی چی", "یعنی چیه", "یعنی چی؟",
    "بهم یادش بده", "به من یادش بده", "یادش بده", "یادم بده",
    "بهم یاد بده", "به من یاد بده", "برام توضیح بده", "برام بگو",
    "حلش کن", "حل کن", "قدم به قدم", "مرحله به مرحله", "کمکم کن",
    "بگو چرا", "چرا", "چطوری", "چطور", "اوکی", "خب",
    "آره", "بله", "باشه", "نه", "خیر",
})
_FOLLOWUP_PREFIXES = (
    "ساده تر", "بیشتر توضیح", "بیشتر بگو", "دوباره", "ادامه بده",
    "مثال دیگه", "یه مثال دیگه", "یک مثال دیگه", "بهم یاد", "یادم بده",
    "کمکم کن", "حلش کن", "قدم به قدم", "مرحله به مرحله",
)

# ---- roadmap requests ------------------------------------------------------
_ROADMAP_KEYWORDS = ("درسنامه", "درس نامه", "نقشه راه", "رودمپ", "roadmap",
                     "برنامه یادگیری", "برنامه مطالعه", "مسیر یادگیری")
_REQUEST_MARKERS = ("بساز", "بده", "بهم", "برام", "درست کن", "بکن",
                    "میخوام", "می خواهم", "میخواهم", "لطفا")


def _is_greeting(text: str) -> bool:
    bare = _bare(text)
    if not bare:
        return False
    if bare in _GREET_PHRASES:
        return True
    words = bare.split()
    if words and all(word in _GREET_WORDS for word in words):
        return True
    return False


def _is_roadmap_request(text: str) -> bool:
    folded = _fold(text)
    if not any(keyword in folded for keyword in _ROADMAP_KEYWORDS):
        return False
    return any(marker in folded for marker in _REQUEST_MARKERS)


def _last_assistant_asks(history: Optional[List[Dict]]) -> bool:
    for turn in reversed(history or []):
        if not isinstance(turn, dict):
            continue
        if turn.get("role") == "assistant":
            return str(turn.get("content") or "").rstrip().endswith(("؟", "?"))
    return False


def _is_followup(text: str, history: Optional[List[Dict]]) -> bool:
    has_assistant = any(
        isinstance(turn, dict) and turn.get("role") == "assistant"
        and str(turn.get("content") or "").strip()
        for turn in (history or []))
    if not has_assistant:
        return False
    bare = _bare(text)
    if not bare:
        return False
    if bare in _FOLLOWUP_EXACT:
        return True
    words = bare.split()
    if len(words) <= 4 and any(bare.startswith(prefix) for prefix in _FOLLOWUP_PREFIXES):
        return True
    if bare in _LAST_QUESTION_ANSWERS and _last_assistant_asks(history):
        return True
    return False


def classify(message: str, history: Optional[List[Dict]] = None) -> Dict:
    """Route one primary tutor message. Never calls a model or the network."""
    message = (message or "").strip()
    if not message:
        return {"intent": RAG_QUESTION, "standalone_query": message,
                "reason": "empty_message"}
    if _is_roadmap_request(message):
        return {"intent": ROADMAP_REQUEST, "standalone_query": message,
                "reason": "roadmap_keyword"}
    if _is_greeting(message):
        return {"intent": UNRELATED, "standalone_query": message,
                "reason": "greeting_or_smalltalk"}
    if _is_followup(message, history):
        return {"intent": FOLLOWUP, "standalone_query": message,
                "reason": "followup_marker"}
    return {"intent": RAG_QUESTION, "standalone_query": message,
            "reason": "standalone_question"}
