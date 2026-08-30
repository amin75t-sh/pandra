#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Turn planner for the tutor chat.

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

# Persian folding for literal matching: a student types «می‌خوام» or
# «میخوام», «سؤال» or «سوال», and the chip text itself carries ZWNJ.
_FA_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه",
                          "\u200c": " ", "أ": "ا", "إ": "ا"})


def _fold_marker(text):
    return " ".join(str(text).translate(_FA_FOLD).lower().split())

# Intents. Bare string literals, mirroring subject_router's convention (no Enum).
RAG_QUESTION = "rag_question"      # substantive question -> retrieve from corpus
FOLLOWUP = "followup"              # follow-up / chitchat / meta -> direct reply, no RAG
ROADMAP_REQUEST = "roadmap_request"  # explicit "give me a roadmap about X" -> planner
QUIZ_REQUEST = "quiz_request"      # "ask ME a question" -> quiz generator, never RAG
OFF_SUBJECT = "off_subject"        # a real school question, but for ANOTHER subject
UNRELATED = "unrelated"            # not a high-school textbook question at all

QUESTION_TYPES = {
    "conceptual", "calculation", "comparison", "why_how",
    "broad_learning", "followup", "ambiguous", "false_premise", "quick_check",
}
ANSWER_DEPTHS = {"brief", "standard", "deep"}
NEXT_ACTION_TYPES = {
    "simplify", "worked_example", "similar_exercise",
    "prerequisite_review", "quick_check", "harder_question",
}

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


# Deterministic quiz-request detector. The quick_check / harder_question chips
# post a FIXED Persian sentence that we author ourselves in
# backend/app/services/tutor_service.py:_NEXT_ACTIONS — so classifying it with an
# LLM is guessing at a string we already know. Worse, it guesses inconsistently:
# the same message was routed to `followup` by one model and to `rag_question`
# (which answers with a lecture instead of asking anything) by another.
#
# Matching is on the chip's own wording plus the close paraphrases a student
# might type, and REQUIRES the ask-me direction — «یک سؤال از من بپرس» triggers,
# «نقش دستوری چیست؟» (a question that merely contains «سؤال») does not.
_QUIZ_ASK_ME = (
    "از من بپرس", "ازم بپرس", "از من سوال", "از من سؤال", "ازم سوال", "ازم سؤال",
    "منو امتحان کن", "من را امتحان کن", "امتحانم کن", "محکم بزن",
    "خودم را محک بزنم", "خودم رو محک بزنم", "محک بزن",
    "quiz me", "test me", "ask me",
)
# Phrasings that ask for a HARDER question. Routed down the same path with
# difficulty=hard rather than a second branch — one path, one place to break.
_QUIZ_HARDER = ("سخت‌تر", "سخت تر", "سختتر", "دشوارتر", "harder", "more difficult")


# The harder_question chip says «... مطرح کن», not «از من بپرس», so a second
# trigger is needed: a word for "question" together with a verb that means "pose
# one". Both halves are required, which is what keeps «سؤال آزمون یعنی چی؟» (a
# question ABOUT exams) from triggering a quiz.
_QUIZ_NOUNS = ("سوال", "سؤال", "پرسش", "تست", "question")
_QUIZ_POSE_VERBS = ("مطرح کن", "بپرس", "طرح کن", "بده ازم", "ask")


def _detect_quiz_request(message: str):
    """Return {"difficulty": ...} if `message` asks to BE asked a question, else None."""
    low = _fold_marker(message)
    if not low:
        return None
    asks_me = any(_fold_marker(m) in low for m in _QUIZ_ASK_ME)
    poses = (any(_fold_marker(n) in low for n in _QUIZ_NOUNS)
             and any(_fold_marker(v) in low for v in _QUIZ_POSE_VERBS))
    if not (asks_me or poses):
        return None
    harder = any(_fold_marker(m) in low for m in _QUIZ_HARDER)
    return {"difficulty": "hard" if harder else "medium"}


def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


# ---------- LLM prompt ------------------------------------------------------
SYS = """تو «برنامه‌ریز هر نوبت» یک دستیار آموزشی فارسی برای دبیرستان هستی.
گفتگو به یک «درسِ انتخاب‌شده» محدود است که در ورودی با کلید subject می‌آید.
درس‌های سامانه: شیمی، فیزیک، ریاضی، عربی، زیست‌شناسی، فارسی.
برای پیام جدیدِ دانش‌آموز، با توجه به تاریخچهٔ گفت‌وگو و درسِ انتخاب‌شده، مسیر پاسخ و نیاز آموزشی بعدی را تعیین کن.

- intent = "rag_question": پیام یک پرسش/درخواستِ درسیِ مستقل و مربوط به «همان درسِ انتخاب‌شده» است که باید در کتاب درسی جست‌وجو شود
  (مثلاً وقتی درس «شیمی» است: «استوکیومتری چیه؟»، «فرمول آرنیوس رو بنویس»، «یک تمرین از فصل اسید و باز بده»).
- intent = "followup": پیام فقط یک بازبیان، ساده‌سازی یا گفت‌وگوی کوتاه است که از متن پاسخ قبلی قابل انجام است
  (مثلاً «خیلی ساده توضیح بده»، «مرسی»، «منظورت چیه؟»). این‌ها هرگز «نامرتبط» نیستند.
  درخواست مثال تازه، تمرین تازه (همراه با راه‌حل) یا ادعای درسی جدید را rag_question بده و با کمک تاریخچه standalone_query مستقل بساز تا دوباره از کتاب بازیابی شود.
  اما اگر دانش‌آموز می‌خواهد «از او» سؤال پرسیده شود (مثلاً «یک سؤال از من بپرس»، «منو امتحان کن»، «سؤال سخت‌تر مطرح کن»)، این rag_question نیست؛ intent را quiz_request بده.
- intent = "roadmap_request": درخواست صریحِ یک «نقشه راه / رودمپ / برنامهٔ یادگیری» برای یک مبحث.
  در این حالت topic را برابر موضوعِ خالص (بدون واژهٔ رودمپ/نقشه راه) قرار بده.
- intent = "quiz_request": دانش‌آموز می‌خواهد سامانه «از او» سؤال بپرسد تا خودش را بسنجد
  (مثلاً «یک سؤال کوتاه از من بپرس»، «خودم را محک بزنم»، «یک سؤال سخت‌تر مطرح کن»).
  اگر سؤالِ سخت‌تر خواست، difficulty را "hard" بگذار، وگرنه "medium".
- intent = "off_subject": پیام یک پرسشِ درسیِ واقعی است، اما به‌روشنی به «درسِ دیگری» (نه درسِ انتخاب‌شده) تعلق دارد
  (مثلاً درسِ انتخاب‌شده «شیمی» است ولی دانش‌آموز دربارهٔ «قوانین نیوتن» یا «انتگرال» می‌پرسد).
  در این حالت detected_subject را برابر نام آن درسِ دیگر از فهرست بالا قرار بده.
- intent = "unrelated": پیام اصلاً یک پرسشِ درسیِ دبیرستان نیست
  (مثلاً «برام کد پایتون بنویس»، «یک جوک بگو»، «امروز چندشنبه است؟»، درخواست‌های شخصی یا خارج از درس).

همچنین، اگر intent = "rag_question" است و پیام به‌تنهایی مستقل نیست (مثلاً فقط «یک مثال بده»)،
آن را به یک پرسشِ مستقلِ فارسی بازنویسی کن؛ اگر از قبل مستقل است، standalone_query را همان پیام قرار بده.

question_type را دقیقاً یکی از این موارد انتخاب کن:
- conceptual: تعریف یا توضیح یک مفهوم
- calculation: حل عددی، فرمول یا محاسبه
- comparison: مقایسهٔ دو یا چند مفهوم
- why_how: سؤال چرایی، چگونگی یا سازوکار
- broad_learning: درخواست آموزش گسترده یا چندمرحله‌ای
- followup: ادامهٔ وابسته به گفت‌وگوی قبلی
- ambiguous: پیام درسی که دو برداشت متفاوت و مهم دارد
- false_premise: پیام درسی که یک ادعای نادرست را به‌عنوان واقعیت بیان می‌کند
  (مثلاً «گلستان مال امام زمانه» یا «آب در ۵۰ درجه می‌جوشد»). این را فقط وقتی بده که
  ادعا واقعاً نادرست باشد، نه وقتی پرسش صرفاً مبهم یا بدعبارت است.

answer_depth را این‌طور تعیین کن:
- brief: سؤال نقطه‌ای، درخواست صریحِ پاسخ کوتاه، یا پرسشِ کوتاه با لحن خودمانی و مبتدی
  (مثلاً «تشبیه چیه؟»، «اسید یعنی چی؟»، «مول چیه»). لحن خودمانی («چیه»، «یعنی چی»، «چجوریه»)
  نشانهٔ روشنِ دانش‌آموزِ مبتدی است و باید پاسخِ کوتاه و ساده بگیرد، نه پاسخِ مفصل.
- deep: درخواست آموزش گسترده یا یادگیری یک مبحث از صفر.
- standard: بقیهٔ موارد.

برای بیشتر پاسخ‌های آموزشی حداکثر دو next_action_types مرتبط از این فهرست انتخاب کن:
simplify, worked_example, similar_exercise, prerequisite_review, quick_check, harder_question.
برای پیام‌های unrelated، off_subject، تشکر و درخواست صریح Roadmap آرایه را خالی بگذار.

قاعدهٔ Roadmap:
- برای درخواست صریح نقشه راه، یادگیری از صفر، موضوع چندمرحله‌ای، ضعف تکرارشوندهٔ پیش‌نیاز یا آمادگی یک هدف مانند امتحان، needed=true بده.
- برای تعریف، یک محاسبه، یک مثال یا پیگیری کوتاه needed=false بده.
- title عنوان کوتاه موضوع باشد؛ reason_code یکی از explicit_request, multi_step_topic, prerequisite_gap, goal_based_learning باشد.
- در درخواست صریح نقشه راه، explicit=true؛ در پیشنهاد فعال سیستم، explicit=false.

قواعد:
1) فقط یک intent از بین "rag_question"، "followup"، "roadmap_request"، "off_subject"، "unrelated" برگردان.
2) اگر مبحث می‌تواند بخشی از درسِ انتخاب‌شده باشد، rag_question بده و به off_subject نرو؛ تصمیمِ نبودِ محتوا با جست‌وجو گرفته می‌شود، نه اینجا.
3) followupها را هرگز unrelated نکن.
4) standalone_query را همیشه پر کن. برای roadmap_request، topic را پر کن. برای off_subject، detected_subject را پر کن.
5) دلیل کوتاه را در reason بنویس.
6) فقط JSON معتبر مطابق دقیقاً همین اسکیمای خروجی بده. هیچ متن یا markdown خارج از JSON نیاور."""

SCHEMA_HINT = """خروجی دقیقاً این ساختار را داشته باشد:
{"intent":"rag_question|followup|roadmap_request|quiz_request|off_subject|unrelated","standalone_query":"","topic":"","detected_subject":"","difficulty":"","reason":"","question_type":"conceptual|calculation|comparison|why_how|broad_learning|followup|ambiguous|false_premise","answer_depth":"brief|standard|deep","false_claim":"","learning_signals":[],"next_action_types":[],"roadmap":{"needed":false,"explicit":false,"title":"","reason_code":"","reason":""}}

اگر question_type برابر false_premise است، false_claim را برابر همان ادعای نادرستِ دانش‌آموز
قرار بده (کوتاه و به زبان خودش). در غیر این صورت false_claim را خالی بگذار."""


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
        max_tokens=500, temperature=0.0))


# Casual Persian register: the clearest signal a student is a beginner asking for
# something simple. «تشبیه چیه؟» and «تشبیه چیست؟» used to take the same path and
# both got a five-heading document.
_CASUAL_MARKERS = ("چیه", "چیه؟", "یعنی چی", "یعنی چیه", "چجوریه", "چطوریه",
                   "چیکار", "چیکاره", "کیه")


def _looks_casual(message):
    """Whether the message reads as a short, informal beginner question."""
    text = " ".join(str(message or "").split())
    if len(text.split()) > 8:
        return False
    return any(marker in text for marker in _CASUAL_MARKERS)


def _fallback_plan(message, reason="planner_fallback"):
    """Safe, useful plan when the model is unavailable or malformed."""
    low = message.lower()
    if any(token in low for token in ("محاسبه", "حساب", "حل کن", "چقدر", "فرمول")):
        question_type = "calculation"
        actions = ["similar_exercise", "quick_check"]
    elif any(token in low for token in ("فرق", "تفاوت", "مقایسه")):
        question_type = "comparison"
        actions = ["quick_check"]
    elif any(token in low for token in ("چرا", "چگونه", "چطور")):
        question_type = "why_how"
        actions = ["worked_example", "quick_check"]
    else:
        question_type = "conceptual"
        actions = ["worked_example", "quick_check"]
    return {
        "intent": RAG_QUESTION,
        "standalone_query": message,
        "reason": reason,
        "question_type": question_type,
        "answer_depth": "brief" if _looks_casual(message) else "standard",
        "learning_signals": [],
        "next_action_types": actions,
        "roadmap": {"needed": False, "explicit": False, "title": "",
                    "reason_code": "", "reason": ""},
    }


def _ground(data, message):
    """Re-ground the model's decision against a known-good shape. An unknown or
    missing intent falls back to ``rag_question`` with the original message, so a
    malformed LLM output never breaks the tutor — worst case is today's
    behaviour (always retrieve on the literal message)."""
    intent = (data.get("intent") or "").strip()
    if intent not in (RAG_QUESTION, FOLLOWUP, ROADMAP_REQUEST, QUIZ_REQUEST,
                      OFF_SUBJECT, UNRELATED):
        return _fallback_plan(message, "planner_unknown_intent_fallback")
    # Guard disabled -> the two guard verdicts collapse to a normal question, so
    # retrieval's «not found in books» stays the only backstop (legacy behaviour).
    if intent in (OFF_SUBJECT, UNRELATED) and not _GUARD_ENABLED:
        return _fallback_plan(message, "guard_disabled")
    standalone = (str(data.get("standalone_query") or "")).strip() or message
    reason = (str(data.get("reason") or "")).strip()
    question_type = str(data.get("question_type") or "").strip()
    if question_type not in QUESTION_TYPES:
        question_type = "followup" if intent == FOLLOWUP else "conceptual"
    answer_depth = str(data.get("answer_depth") or "").strip()
    if answer_depth not in ANSWER_DEPTHS:
        if question_type == "broad_learning":
            answer_depth = "deep"
        else:
            answer_depth = "brief" if _looks_casual(message) else "standard"
    signals = [str(v).strip() for v in (data.get("learning_signals") or [])
               if str(v).strip()][:4]
    actions = []
    for value in data.get("next_action_types") or []:
        value = str(value).strip()
        if value in NEXT_ACTION_TYPES and value not in actions:
            actions.append(value)
    actions = actions[:2]
    if not actions and intent == RAG_QUESTION:
        actions = _fallback_plan(message)["next_action_types"]
    if intent in (OFF_SUBJECT, UNRELATED, ROADMAP_REQUEST, QUIZ_REQUEST):
        actions = []

    raw_roadmap = data.get("roadmap") if isinstance(data.get("roadmap"), dict) else {}
    roadmap = {
        "needed": bool(raw_roadmap.get("needed")),
        "explicit": bool(raw_roadmap.get("explicit")),
        "title": str(raw_roadmap.get("title") or "").strip(),
        "reason_code": str(raw_roadmap.get("reason_code") or "").strip(),
        "reason": str(raw_roadmap.get("reason") or "").strip(),
    }
    if not roadmap["title"]:
        roadmap["needed"] = False

    # The router's rewrite deliberately strips a false claim so retrieval isn't
    # poisoned by it («امام زمانه» pulled the query vector onto «زمانه»). That
    # means the answer model would never see the claim at all, so it is carried
    # forward explicitly instead.
    false_claim = str(data.get("false_claim") or "").strip()
    if question_type != "false_premise":
        false_claim = ""
    out = {
        "intent": intent, "standalone_query": standalone, "reason": reason,
        "question_type": question_type, "answer_depth": answer_depth,
        "false_claim": false_claim,
        "learning_signals": signals, "next_action_types": actions,
        "roadmap": roadmap,
    }
    if intent == ROADMAP_REQUEST:
        # for the roadmap path the load-bearing field is `topic`; prefer the
        # model's topic, fall back to the (cleaned) standalone_query / message.
        topic = (str(data.get("topic") or "")).strip() or standalone or message
        out["topic"] = topic
        out["question_type"] = "broad_learning"
        out["answer_depth"] = "deep"
        out["roadmap"] = {"needed": True, "explicit": True, "title": topic,
                          "reason_code": "explicit_request",
                          "reason": "کاربر صریحاً ساخت نقشهٔ راه را درخواست کرده است."}
    elif intent == QUIZ_REQUEST:
        out["difficulty"] = ("hard" if str(data.get("difficulty") or "").strip() == "hard"
                             else "medium")
        out["question_type"] = "quick_check"
        out["answer_depth"] = "brief"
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
        return _fallback_plan(message, "empty_message")

    # Deterministic roadmap-request shortcut. Runs before the LLM and regardless
    # of history: an explicit «یه رودمپ بده از استوکیومتری» is a meta-request
    # that must never go to the textbook vector store (it would find nothing and
    # bounce back as «در کتاب‌ها یافت نشد»). Faster + more reliable than the LLM.
    topic = _detect_roadmap_request(message)
    if topic is not None:
        return {
            "intent": ROADMAP_REQUEST, "standalone_query": message,
            "topic": topic, "reason": "roadmap_keyword",
            "question_type": "broad_learning", "answer_depth": "deep",
            "learning_signals": [], "next_action_types": [],
            "roadmap": {"needed": True, "explicit": True, "title": topic,
                        "reason_code": "explicit_request",
                        "reason": "کاربر صریحاً ساخت نقشهٔ راه را درخواست کرده است."},
        }

    # Deterministic quiz-request shortcut. Same reasoning as the roadmap one
    # above, and stronger: the chips send a string this repo authors, so there is
    # nothing to infer. Runs before the LLM and regardless of history.
    quiz = _detect_quiz_request(message)
    if quiz is not None:
        return {
            "intent": QUIZ_REQUEST, "standalone_query": message,
            "reason": "quiz_keyword", "difficulty": quiz["difficulty"],
            "question_type": "quick_check", "answer_depth": "brief",
            "false_claim": "", "learning_signals": [], "next_action_types": [],
            "roadmap": {"needed": False, "explicit": False, "title": "",
                        "reason_code": "", "reason": ""},
        }

    history = list(history or [])
    # First turn of any session: the message is trivially standalone, so with the
    # guard OFF we skip the LLM entirely (keeps the common path round-trip free).
    # With the guard ON we still classify — a wrong-subject / off-topic message
    # usually IS the first turn, so it must be caught here.
    if not history and not _GUARD_ENABLED:
        return _fallback_plan(message, "no_history")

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
        return _fallback_plan(message, "planner_output_unavailable")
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
