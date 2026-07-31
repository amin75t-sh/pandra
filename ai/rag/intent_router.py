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
import os
import re
import json
import sys
from typing import List, Optional, Dict

from ai.rag.clients import chat
from ai.common.logging import get_logger, step

log = get_logger("ai.rag.intent_router")

# Intents. Bare string literals, mirroring subject_router's convention (no Enum).
RAG_QUESTION = "rag_question"      # substantive question -> retrieve from corpus
FOLLOWUP = "followup"              # follow-up / chitchat / meta -> direct reply, no RAG
ROADMAP_REQUEST = "roadmap_request"  # explicit "give me a roadmap about X" -> planner
OFF_SUBJECT = "off_subject"        # a real school question, but for ANOTHER subject
UNRELATED = "unrelated"            # not a high-school textbook question at all

# Topic guard (off_subject / unrelated). On by default; TUTOR_TOPIC_GUARD=0 turns
# it off, restoring the original behaviour: the first turn skips the LLM and the
# two guard verdicts collapse back to rag_question (so the vector store's «not
# found in books» stays the only backstop). The guard must run on the FIRST turn
# too — a wrong-subject or off-topic message usually opens the chat — so with it
# enabled the no-history fast-path yields to one classification round-trip.
_GUARD_ENABLED = os.environ.get("TUTOR_TOPIC_GUARD", "1") != "0"


# Deterministic roadmap-request detector. Run BEFORE the LLM: an explicit
# roadmap request is a meta-request, not a textbook question, so sending it to
# the vector store finds nothing and bounces back as «در کتاب‌ها یافت نشد».
# Catching it by keyword is faster (no LLM round-trip) and far more reliable
# than asking the model. Covers Persian + English phrasings.
_ROADMAP_KEYWORDS = (
    "رودمپ", "نقشه راه", "نقشه‌راه", "نقشه راهم", "نقشه‌راهم",
    "برنامه یادگیری", "برنامهٔ یادگیری", "برنامه مطالعه", "برنامهٔ مطالعه",
    "roadmap", "learning plan", "study plan", "learning path", "مسیر یادگیری",
)
# Filler words/phrases to strip when extracting the topic from a roadmap
# request, so «یه رودمپ بده از استوکیومتری بهم» -> topic «استوکیومتری». Persian
# has no \b word boundary for Arabic script, so we match these as standalone
# tokens delimited by whitespace/leading-trailing punctuation only — never as
# substrings inside other words (which would corrupt «باز» -> «ب»).
_FILLER_WORDS = {
    # persian fillers
    "یه", "یک", "برام", "برای", "من", "بهم", "م", "ام", "لطفاً", "لطفا",
    "به", "و", "یا", "هم", "رو", "را", "از", "درباره", "دربارهٔ", "درباره ی",
    "بده", "بساز", "بکن", "کن", "درست", "لطف", "کنید",
    "می‌خوام", "میخوام", "می‌خواهم", "میخواهم", "مایلم", "خواستم", "می‌خواستم", "میخواستم",
    # english fillers
    "give", "me", "a", "an", "the", "for", "of", "on", "about", "to",
    "i", "want", "need", "make", "build", "create", "generate", "please",
}
# The roadmap keyword phrases themselves, stripped as whole phrases. Multi-word
# phrases are matched before single-word filler removal.
_ROADMAP_PHRASES = (
    "learning plan", "study plan", "learning path",
    "برنامهٔ یادگیری", "برنامه یادگیری", "برنامهٔ مطالعه", "برنامه مطالعه",
    "مسیر یادگیری", "نقشه‌راه", "نقشه راه", "رودمپ",
    "roadmap",
)


def _detect_roadmap_request(message: str):
    """Return the extracted topic if `message` is a roadmap request, else None.

    A request is any message containing a roadmap keyword AND a request verb
    (so «رودمپ چیه؟» — a question ABOUT roadmaps — does not trigger a build).
    The topic is the message with roadmap phrases + filler words stripped;
    if nothing meaningful is left we return the full message as the topic so
    the planner still gets something to work with."""
    low = message.lower()
    if not any(kw in low for kw in _ROADMAP_KEYWORDS):
        return None
    # needs a verb-ish request marker so we don't misfire on «رودمپ چیه؟». Note
    # Persian input often omits the ZWNJ (میخوام vs می‌خوام), so include both.
    request_markers = ("بده", "بساز", "بکن", "درست کن", "مایلم",
                       "می‌خوام", "میخوام", "می‌خواهم", "میخواهم",
                       "want", "need", "make", "build", "create", "give", "generate")
    if not any(m in low for m in request_markers):
        return None
    # 1) remove whole roadmap phrases first (case-insensitive, multi-word safe)
    cleaned = message
    for phrase in _ROADMAP_PHRASES:
        cleaned = re.sub(re.escape(phrase), " ", cleaned, flags=re.IGNORECASE)
    # 2) remove standalone filler tokens (whitespace-delimited, so «از» inside
    #    «باز» is untouched)
    tokens = [t for t in re.split(r"[\s،.,?!:؛]+", cleaned) if t]
    kept = [t for t in tokens if t.lower() not in _FILLER_WORDS]
    topic = " ".join(kept).strip(" .،?!:؛")
    return topic or message


def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


# ---------- LLM prompt ------------------------------------------------------
SYS = """تو «مسیریاب و نگهبانِ نیت» یک دستیار آموزشی فارسی برای دبیرستان هستی.
گفتگو به یک «درسِ انتخاب‌شده» محدود است که در ورودی با کلید subject می‌آید.
درس‌های سامانه: شیمی، فیزیک، ریاضی، عربی، زیست‌شناسی، فارسی.
برای پیام جدیدِ دانش‌آموز، با توجه به تاریخچهٔ گفت‌وگو و درسِ انتخاب‌شده، دقیقاً یکی از تصمیم‌های زیر را بگیر:

- intent = "rag_question": پیام یک پرسش/درخواستِ درسیِ مستقل و مربوط به «همان درسِ انتخاب‌شده» است که باید در کتاب درسی جست‌وجو شود
  (مثلاً وقتی درس «شیمی» است: «استوکیومتری چیه؟»، «فرمول آرنیوس رو بنویس»، «یک تمرین از فصل اسید و باز بده»).
- intent = "followup": پیام یک پیگیری، ساده‌سازی، یا گفت‌وگوی کوتاه است که فقط با پیام‌های قبلی معنا دارد
  (مثلاً «خیلی ساده توضیح بده»، «یک مثال حل‌شده نشانم بده»، «مرسی»، «بازم؟»، «منظورت چیه؟»). این‌ها هرگز «نامرتبط» نیستند.
- intent = "roadmap_request": درخواست صریحِ یک «نقشه راه / رودمپ / برنامهٔ یادگیری» برای یک مبحث.
  در این حالت topic را برابر موضوعِ خالص (بدون واژهٔ رودمپ/نقشه راه) قرار بده.
- intent = "off_subject": پیام یک پرسشِ درسیِ واقعی است، اما به‌روشنی به «درسِ دیگری» (نه درسِ انتخاب‌شده) تعلق دارد
  (مثلاً درسِ انتخاب‌شده «شیمی» است ولی دانش‌آموز دربارهٔ «قوانین نیوتن» یا «انتگرال» می‌پرسد).
  در این حالت detected_subject را برابر نام آن درسِ دیگر از فهرست بالا قرار بده.
- intent = "unrelated": پیام اصلاً یک پرسشِ درسیِ دبیرستان نیست
  (مثلاً «برام کد پایتون بنویس»، «یک جوک بگو»، «امروز چندشنبه است؟»، درخواست‌های شخصی یا خارج از درس).

همچنین، اگر intent = "rag_question" است و پیام به‌تنهایی مستقل نیست (مثلاً فقط «یک مثال بده»)،
آن را به یک پرسشِ مستقلِ فارسی بازنویسی کن؛ اگر از قبل مستقل است، standalone_query را همان پیام قرار بده.

قواعد:
1) فقط یک intent از بین "rag_question"، "followup"، "roadmap_request"، "off_subject"، "unrelated" برگردان.
2) اگر مبحث می‌تواند بخشی از درسِ انتخاب‌شده باشد، rag_question بده و به off_subject نرو؛ تصمیمِ نبودِ محتوا با جست‌وجو گرفته می‌شود، نه اینجا.
3) followupها را هرگز unrelated نکن.
4) standalone_query را همیشه پر کن. برای roadmap_request، topic را پر کن. برای off_subject، detected_subject را پر کن.
5) دلیل کوتاه را در reason بنویس.
6) فقط JSON معتبر مطابق دقیقاً همین اسکیمای خروجی بده. هیچ متن یا markdown خارج از JSON نیاور."""

SCHEMA_HINT = """خروجی دقیقاً این ساختار را داشته باشد:
{"intent":"rag_question|followup|roadmap_request|off_subject|unrelated","standalone_query":"","topic":"","detected_subject":"","reason":""}"""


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
    if intent not in (RAG_QUESTION, FOLLOWUP, ROADMAP_REQUEST, OFF_SUBJECT, UNRELATED):
        return {"intent": RAG_QUESTION, "standalone_query": message,
                "reason": "router_unknown_intent_fallback"}
    # Guard disabled -> the two guard verdicts collapse to a normal question, so
    # retrieval's «not found in books» stays the only backstop (legacy behaviour).
    if intent in (OFF_SUBJECT, UNRELATED) and not _GUARD_ENABLED:
        return {"intent": RAG_QUESTION, "standalone_query": message,
                "reason": "guard_disabled"}
    standalone = (str(data.get("standalone_query") or "")).strip() or message
    reason = (str(data.get("reason") or "")).strip()
    out = {"intent": intent, "standalone_query": standalone, "reason": reason}
    if intent == ROADMAP_REQUEST:
        # for the roadmap path the load-bearing field is `topic`; prefer the
        # model's topic, fall back to the (cleaned) standalone_query / message.
        topic = (str(data.get("topic") or "")).strip() or standalone or message
        out["topic"] = topic
    elif intent == OFF_SUBJECT:
        # the guard message names the subject the question actually belongs to.
        out["detected_subject"] = (str(data.get("detected_subject") or "")).strip()
    return out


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

    # Deterministic roadmap-request shortcut. Runs before the LLM and regardless
    # of history: an explicit «یه رودمپ بده از استوکیومتری» is a meta-request
    # that must never go to the textbook vector store (it would find nothing and
    # bounce back as «در کتاب‌ها یافت نشد»). Faster + more reliable than the LLM.
    topic = _detect_roadmap_request(message)
    if topic is not None:
        return {"intent": ROADMAP_REQUEST, "standalone_query": message,
                "topic": topic, "reason": "roadmap_keyword"}

    history = list(history or [])
    # First turn of any session: the message is trivially standalone, so with the
    # guard OFF we skip the LLM entirely (keeps the common path round-trip free).
    # With the guard ON we still classify — a wrong-subject / off-topic message
    # usually IS the first turn, so it must be caught here.
    if not history and not _GUARD_ENABLED:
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
