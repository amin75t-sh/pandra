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
from ai.rag.conversation_notes import format_notes
from ai.rag.page_range import detect_page_range
from ai.common.logging import get_logger, step
from ai.config import SUBJECTS, get_prompt, render_prompt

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
    "رودمپ", "درسنامه", "درسنامه‌ها", "درسنامه‌ام", "درسنامه‌هم", "نقشه راه", "نقشه‌راه", "نقشه راهم", "نقشه‌راهم",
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
    "مسیر یادگیری", "درسنامه", "درسنامه‌ها", "نقشه‌راه", "نقشه راه", "رودمپ",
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


def _asks_for_guiding_question(message: str) -> bool:
    cues = (
        "سؤال راهنما", "سوال راهنما", "پرسش راهنما", "کجا اشتباه کردم",
        "کجا اشتباه رفتم", "کجاش اشتباه", "اشتباه من کجا", "اشتباه منو پیدا",
        "where i went wrong", "where i made a mistake",
    )
    # A mistake mentioned before a separate request for a fresh quiz is history,
    # not a request for help with that mistake.
    return any(
        _detect_quiz_request(clause) and any(cue in _fold_marker(clause) for cue in cues)
        for clause in re.split(r"[.!?؟؛;\n]+", message)
    )


def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


# ---------- LLM prompt ------------------------------------------------------
# Prompt text lives in ai/config/prompts.yaml (intent_router.system /
# intent_router.schema_hint) so it can be edited without touching this file.
# The subject list comes from the registry: a hand-written list once named six
# subjects, and the model then read «سواد رسانه چیه» as no school subject at all.
SYS = render_prompt("intent_router.system",
                    subjects="، ".join(s["subject"] for s in SUBJECTS))
SCHEMA_HINT = get_prompt("intent_router.schema_hint")


def _payload(message, history, subject):
    return {
        "subject": subject,
        "new_message": message,
        "history": history or [],
    }


def _classify_llm(message, history, subject, notes=None):
    """One classification attempt via the chat LLM. Raises on any failure.
    `notes` (facts from earlier in the chat than `history` reaches) go before
    the input, so a «همون مسئله» long after the problem was stated resolves."""
    user = SCHEMA_HINT
    notes_block = format_notes(notes)
    if notes_block:
        user += "\n\n" + notes_block
    user += "\n\nورودی:\n" + json.dumps(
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


# Register: does the learner write spoken Persian? Single words that only the
# spoken form uses, compared with ZWNJ removed (students type «میشه» and «می‌شه»).
# «را» and «چیست» are deliberately absent from both lists: they are ordinary
# written Persian, and reading them as "formal" would change the voice for most
# learners, who write neutrally.
_SPOKEN_WORDS = frozenset({
    "چیه", "چیا", "چجوری", "چجوریه", "چطوری", "چطوریه", "چیکار", "چیکاره", "کیه",
    "اینو", "اونو", "اینا", "اونا", "یه", "رو", "دیگه", "خب", "مرسی", "آره",
    "نفهمیدم", "نفهمیدمش", "نگرفتم", "نمیفهمم", "میشه", "نمیشه", "میخوام",
    "میخواد", "میکنه", "میکنن", "داره", "دارن", "میده", "میره", "میاد", "هستن",
})
# A spoken present-tense verb written with its ZWNJ: «می‌مونه», «نمی‌شه». The
# ZWNJ is required, so a noun like «میوه» or «میله» never matches.
_SPOKEN_VERB = re.compile("^ن?می‌\\S+ه$")
# Polite written forms. Only these outweigh spoken words in the same message.
_FORMAL_WORDS = frozenset({"دهید", "کنید", "بفرمایید", "نمایید", "میباشد",
                           "بفرمائید", "بگویید", "بدهید"})
_TOKEN_SPLIT = re.compile(r"[\s،,.?!؟:؛«»()\"']+")
# _FA_FOLD without its ZWNJ->space rule: _SPOKEN_VERB needs the ZWNJ intact.
_FA_FOLD_LETTERS = {k: v for k, v in _FA_FOLD.items() if k != ord("‌")}
# How many of the learner's earlier messages to consult when this one is neutral.
_REGISTER_LOOKBACK = 3


def _register_of(text):
    """'casual', 'formal' or None (nothing to go on) for one message."""
    folded = str(text or "").translate(_FA_FOLD_LETTERS)
    spoken = formal = 0
    tokens = _TOKEN_SPLIT.split(folded)
    for i, token in enumerate(tokens):
        bare = token.replace("‌", "")
        # «رو به بالا», «رو به افزایش» is written Persian (physics says it a lot)
        if bare == "رو" and i + 1 < len(tokens) and tokens[i + 1] == "به":
            continue
        if bare in _SPOKEN_WORDS or _SPOKEN_VERB.match(token):
            spoken += 1
        elif bare in _FORMAL_WORDS:
            formal += 1
    if "یعنی چی" in " ".join(folded.split()):
        spoken += 1
    if spoken > formal:
        return "casual"
    if formal > spoken:
        return "formal"
    return None


def speaks_casually(message, history=None):
    """Whether the learner writes spoken Persian, so the tutor should answer in it.

    This message decides when it shows a register; a neutral one («فتوسنتز»)
    takes the learner's most recent message that does. Only the learner's own
    turns count — the tutor's prose is never their voice."""
    register = _register_of(message)
    if register is None:
        earlier = [m.get("content") for m in (history or [])
                   if m.get("role") == "user"]
        for text in reversed(earlier[-_REGISTER_LOOKBACK:]):
            register = _register_of(text)
            if register is not None:
                break
    return register == "casual"


# «این درس», «همین درسه»: the learner pointing at the selected subject itself.
_THIS_SUBJECT = re.compile(r"(?:^|\s)(?:این|همین)\s+درس")
# Words a subject name can drop when typed: «سواد رسانه» for «سواد رسانه‌ای».
_NAME_SUFFIXES = {"ای", "و"}


def _asks_about_subject(message, subject):
    """Whether `message` points at the selected subject itself — «این درسه چیه»,
    «سواد رسانه چیه». That is a question for the subject's own book, never
    `unrelated`, whatever the planner thought."""
    text = _fold_marker(message)
    if _THIS_SUBJECT.search(text):
        return True
    words = [w for w in _fold_marker(subject or "").split()
             if w not in _NAME_SUFFIXES]
    tokens = set(text.split())
    return bool(words) and all(w in tokens for w in words)


# Short mid-conversation option/choice continuations (e.g. «قلب سر دست چشم
# کدوم یکی», «کدومشه», «گزینه ب») that look non-academic out of context and
# must stay on `followup` when there is already a tutor reply in history.
_CHOICE_FOLLOWUP_CUES = (
    "کدوم یکی", "کدام یکی", "کدام یک", "کدومشه", "کدومه", "کدومش",
    "گزینه الف", "گزینه ب", "گزینه ج", "گزینه د",
    "گزینه 1", "گزینه 2", "گزینه 3", "گزینه 4",
    "گزینه ۱", "گزینه ۲", "گزینه ۳", "گزینه ۴",
)


def _looks_like_choice_followup(message, history):
    if not history or not any(turn.get("role") == "assistant" for turn in history):
        return False
    folded = _fold_marker(message)
    if not folded or len(folded.split()) > 16:
        return False
    return any(_fold_marker(cue) in folded for cue in _CHOICE_FOLLOWUP_CUES)


class PlannerUnavailable(RuntimeError):
    """The turn planner could not classify a message that has conversation history.

    Deliberately NOT turned into ``rag_question`` (RAG-006). With history, the
    message is often a follow-up -- «ساده‌ترش کن», «یه مثال دیگه» -- whose meaning
    lives in the previous turns. Searching the textbook for those words verbatim
    finds nothing or something unrelated, and the learner gets either a baffling
    «در کتاب پیدا نشد» or a fluent answer to a question they did not ask. A
    technical failure has to look like one: the learner is told to retry and
    nothing is saved.

    A first message has no such ambiguity (it is standalone by definition), so
    that path still falls back to searching -- see ``classify``.
    """

    USER_MESSAGE = "سیستم شلوغ است، لطفاً دوباره تلاش کنید."

    def __init__(self, detail: str = ""):
        super().__init__(f"turn planner unavailable: {detail}" if detail
                         else "turn planner unavailable")
        self.user_message = self.USER_MESSAGE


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


def _ground(data, message, subject=None, history=None):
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
    if intent == UNRELATED and subject and _asks_about_subject(message, subject):
        plan = _fallback_plan(f"درس {subject} دربارهٔ چیست و چه مباحثی دارد؟",
                              "asks_about_selected_subject")
        plan["answer_depth"] = "brief" if _looks_casual(message) else "standard"
        return plan
    if intent == UNRELATED and _looks_like_choice_followup(message, history):
        intent = FOLLOWUP
        reason = reason or "choice_followup_override"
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
                          "reason": "کاربر صریحاً ساخت درسنامه را درخواست کرده است."}
    elif intent == QUIZ_REQUEST:
        out["difficulty"] = ("hard" if str(data.get("difficulty") or "").strip() == "hard"
                             else "medium")
        out["topic"] = str(data.get("topic") or "").strip()
        out["question_type"] = "quick_check"
        out["answer_depth"] = "brief"
    elif intent == OFF_SUBJECT:
        # the guard message names the subject the question actually belongs to.
        out["detected_subject"] = (str(data.get("detected_subject") or "")).strip()
    return out


# ---------- public API ------------------------------------------------------
def classify(message: str, history: Optional[List[Dict]] = None,
             subject: Optional[str] = None,
             notes: Optional[List[str]] = None) -> Dict:
    """Classify the intent of `message` given `history`.

    Returns ``{"intent": "rag_question"|"followup",
               "standalone_query": str, "reason": str}``.

    Determinism guarantees:
      * empty/no history -> ``rag_question`` (no LLM call).
      * a failure (provider error, JSON parse error) on a FIRST message ->
        ``rag_question`` with the original message: it is standalone, so the
        search is still the right one; only the topic guard is skipped.
      * the same failure WITH history -> raises ``PlannerUnavailable``. The
        message may be a follow-up that means nothing on its own (RAG-006)."""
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
                        "reason": "کاربر صریحاً ساخت درسنامه را درخواست کرده است."},
        }

    # Deterministic quiz-request shortcut. Same reasoning as the roadmap one
    # above, and stronger: the chips send a string this repo authors, so there is
    # nothing to infer. Runs before the LLM and regardless of history.
    quiz = _detect_quiz_request(message)
    asks_for_guidance = quiz is not None and _asks_for_guiding_question(message)
    if quiz is not None and not asks_for_guidance:
        return {
            "intent": QUIZ_REQUEST, "standalone_query": message,
            "reason": "quiz_keyword", "difficulty": quiz["difficulty"],
            "question_type": "quick_check", "answer_depth": "brief",
            "false_claim": "", "learning_signals": [], "next_action_types": [],
            "roadmap": {"needed": False, "explicit": False, "title": "",
                        "reason_code": "", "reason": ""},
        }

    # Deterministic page-range shortcut («۲۰ صفحهٔ اول کتاب رو توضیح بده»). The
    # pages are read from the book by number (TutorRagService), so this only has
    # to keep the ask on the RAG path: the LLM has sent it to `followup` (with
    # history) and to `unrelated` (first turn) — and «صفحه ۲۱ تا ۴۰» is
    # standalone whatever came before.
    if detect_page_range(message) is not None:
        return {
            "intent": RAG_QUESTION, "standalone_query": message,
            "reason": "page_range", "question_type": "broad_learning",
            "answer_depth": "deep", "false_claim": "", "learning_signals": [],
            "next_action_types": ["quick_check"],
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
                data = _classify_llm(message, history, subject, notes)
                break
            except Exception as e:  # noqa: BLE001 -- intentional broad fallback
                log.warning("intent_router attempt %d failed: %s: %s",
                            attempt + 1, type(e).__name__, e)
    if not isinstance(data, dict):
        if history:
            raise PlannerUnavailable("no usable planner output after 2 attempts")
        return _fallback_plan(message, "planner_output_unavailable")
    if (data.get("intent") or "").strip() == QUIZ_REQUEST and asks_for_guidance:
        # Keep a new problem on the grounded path even in an ongoing chat.
        # Only an explicit reference with a prior reply can skip retrieval here.
        folded = _fold_marker(message)
        refers_to_exercise = any(phrase in folded for phrase in (
            "همین تمرین", "همون تمرین", "همین مسئله", "همون مسئله",
            "تمرین قبلی", "مسئله قبلی",
        ))
        has_prior_reply = any(turn.get("role") == "assistant" for turn in history)
        intent = FOLLOWUP if refers_to_exercise and has_prior_reply else RAG_QUESTION
        return _ground({"intent": intent, "reason": "guide_own_mistake"},
                       message, subject, history)
    return _ground(data, message, subject, history)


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
