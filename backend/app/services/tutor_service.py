#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tutor service — orchestrates the subject-scoped chat:
  validate/normalize subject -> get-or-create session -> persist messages
  -> delegate answer generation to the AI/RAG boundary.

The route layer only ever calls this service; it never touches the AI provider
directly (that lives behind TutorRagService).
"""
import json
import logging
from typing import Dict, List, Literal, Optional, Tuple

from backend.app.errors import APIError, bad_request, not_found, service_busy
from backend.app.models.auth import User
from backend.app.models.tutor import TutorSession, TutorMessage
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.tutor import SubjectInfo, ChatSession, ChatMessage
from backend.app.services.image_reading_service import (
    ImageReadingService, ImageUnreadable)
from backend.app.services.tutor_memory import TutorMemory, get_tutor_memory
from backend.app.services.reading_reply_router import classify as classify_reading_reply_model
from backend.app.services.tutor_rag_service import TutorRagService
from backend.app.services.tutor_title_service import fallback_title, generate_title

import re

import ai.config as CFG
from backend.app.config import settings
from ai.config.grades import is_learner_subject, mentioned_grade, normalize_grade
from ai.rag.intent_router import PlannerUnavailable, classify as classify_intent
from ai.primary.intent import (
    PlannerUnavailable as PrimaryPlannerUnavailable,
    classify as classify_primary_intent)

log = logging.getLogger("tutor.service")

# How many of the most recent persisted turns to feed the LLM as history. Caps
# token cost on long sessions while keeping enough context to resolve follow-ups
# like «خیلی ساده توضیح بده» / «یک مثال حل‌شده نشانم بده».
MAX_HISTORY_TURNS = 8

_NEXT_ACTIONS = {
    "simplify": ("ساده‌تر توضیح بده", "همین موضوع را خیلی ساده‌تر و با یک مثال روزمره توضیح بده"),
    "worked_example": ("یک مثال حل کنیم", "یک مثال حل‌شده و مرحله‌به‌مرحله از همین موضوع نشان بده"),
    "similar_exercise": ("یک تمرین مشابه", "یک تمرین مشابه از همین موضوع بده و بعد راه‌حلش را توضیح بده"),
    "prerequisite_review": ("مرور پیش‌نیاز", "پیش‌نیازهای این موضوع را کوتاه و مرحله‌ای مرور کن"),
    "quick_check": ("خودم را محک بزنم", "یک سؤال کوتاه از همین موضوع از من بپرس"),
    "harder_question": ("سؤال سخت‌تر", "یک سؤال کمی سخت‌تر از همین موضوع مطرح کن"),
}


# ---- deterministic pending-reading reply classifier ------------------------
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CLASSIFY_PUNCT_RE = re.compile(r"[؟?!.,،؛:«»\"'()\[\]{}<>…\-_/\\]+")


def _fold_reply(text: str) -> str:
    t = str(text or "").translate(_FA_DIGITS)
    t = (t.replace("ي", "ی").replace("ك", "ک").replace("ۀ", "ه")
          .replace("\u200c", " ").replace("\u200d", " "))
    t = _CLASSIFY_PUNCT_RE.sub(" ", t)
    return " ".join(t.split())


# A real OCR correction always beats a confirmation, even if the sentence
# happens to also contain «حل کن» or «توضیح بده».
_CORRECTION_RE = re.compile(
    r"(?:^|\s)(?:اشتباه|غلط|تصحیح|نیست)(?:ه|ی|ید|م|ن|ست|ش)?(?=\s|$)"
    r"|(?:^|\s)نه(?=\s|$)"
    r"|غلط\s+(?:خواند|خوند|خونده|شناخت)"
    r"|به\s+جای"
    r"|عدد\s+\S+(?:\s+\S+){0,3}\s+هست(?=\s|$)"
)


def _fold_set(values) -> set:
    return {_fold_reply(v) for v in values}


_CONFIRM_EXACT = _fold_set((
    "اره", "آره", "بله", "درسته", "درست است", "اوکی", "باشه", "خوبه",
    "آفرین", "افرین", "بزن", "شروع کن", "بگو", "ادامه بده",
    "حل کن", "حلش کن", "جواب بده", "جوابش رو بگو",
    "همه سوال ها رو جواب بده", "همه سؤال‌ها را جواب بده",
    "توضیح بده", "ساده‌تر توضیح بده", "ساده تر توضیح بده",
    "مثال‌های بیشتری بزن", "مثال های بیشتری بزن",
    "جواب یک کلمه‌ای بگو", "می‌خوام باهام کار کنی", "می خوام باهام کار کنی",
    "شروع کن حل کنیم", "باشه حل کن", "اوکی حل کن", "اره حلش کن",
))

_CONFIRM_REQUEST_RES = tuple(re.compile(p) for p in (
    r"(?:^|\s)حل(?:ش|م|شون|شو)?\s+کن(?=\s|$)",
    r"(?:^|\s)جواب(?:\s*ها|ا)?(?:\s*(?:ش|شو|شون))?\s+(?:رو\s+|را\s+)?(?:بگو|بده|بنویس|می\s*خوام)(?=\s|$)",
    r"همه\s+(?:سوال|سؤال)(?:\s*(?:ها|های))?\s*(?:رو\s+|را\s+)?جواب\s+بده",
    r"(?:^|\s)توضیح\s+بده(?=\s|$)",
    r"ساده\s*تر\s+(?:توضیح\s+بده|بگو)",
    r"مثال(?:\s+ها|\s+های|ها|های)?\s+بیشتر(?:ی)?\s+(?:بزن|بده)",
    r"جواب\s+یک\s+کلمه\s*ای\s+بگو",
    r"فقط\s+(?:سوال|سؤال)\s*\d+",
    r"(?:سوال|سؤال)\s*\d+\s+(?:رو\s+|را\s+)?(?:حل\s+کن|بگو|توضیح\s+بده|جواب\s+بده)",
    r"می\s*خوام\s+باهام\s+کار\s+کنی",
    r"یادم\s+بده",
    r"آموزش\s+بده",
    r"شروع\s+کن",
    r"ادامه\s+بده",
))
_AFFIRM_PREFIX_RE = re.compile(
    r"^(?:اره|آره|بله|درسته|درست\s+است|اوکی|باشه|خوبه|آفرین|افرین)(?:\s+|$)")


def _is_confirm_request(text: str) -> bool:
    if text in _CONFIRM_EXACT:
        return True
    return any(rx.search(text) for rx in _CONFIRM_REQUEST_RES)


def _classify_pending_reading_reply(text: str, reading=None) -> Literal["confirm", "correct"]:
    """Tell a confirmation / teaching request from a real OCR correction.

    Obvious cases are deterministic (no LLM, no latency): exact affirmation /
    teaching commands and clear correction wording. Anything else is decided by
    the model (`reading_reply_router`) which sees the pending reading — so a
    natural confirmation like «برو جلو» or «خب درسته» is not sent to
    `revise_reading` just because it is not in a word list. If the model cannot
    decide, the previous deterministic default (`correct`) is kept.
    """
    folded = _fold_reply(text)
    if not folded:
        return "correct"
    if _CORRECTION_RE.search(folded):
        return "correct"
    if _is_confirm_request(folded):
        return "confirm"
    prefix = _AFFIRM_PREFIX_RE.match(folded)
    if prefix:
        rest = folded[prefix.end():].strip()
        if not rest or _is_confirm_request(rest):
            return "confirm"
    if reading is not None:
        try:
            action = classify_reading_reply_model(text, reading)
        except Exception:  # noqa: BLE001 -- classifier must never break the turn
            log.exception("reading reply classifier failed")
            action = None
        if action in ("confirm", "correct"):
            return action
    return "correct"


# ---- topic-based retrieval queries for a photographed question --------------
_OFFICE_QUERY_RE = re.compile(
    r"(?:آزمون|امتحان)\s+(?:نهایی|مستمر)|پاسخ\s+تشریحی|"
    r"(?:خرداد|دی|شهریور)\s+\d+(?:\s+\d{1,4})?|کاربرگ|بارم|نمره|"
    r"نام\s+و\s+نام\s+خانوادگی")
_NAMED_QUESTION_RE = re.compile(r"(?:سوال|سؤال)\s*(?:شماره\s*)?(\d+)")


def _clean_topic_query(raw: str) -> str:
    t = str(raw or "").translate(_FA_DIGITS)
    t = _OFFICE_QUERY_RE.sub(" ", t)
    t = re.sub(r"[،,؛;:()\[\]{}«»\"'?؟!]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -–—")
    return t


def _question_number(raw) -> str:
    match = re.search(r"\d+", str(raw or "").translate(_FA_DIGITS))
    return (match.group(0).lstrip("0") or "0") if match else ""


def _retrieval_queries_for_reading(reading: dict, user_text: str = "") -> List[str]:
    """Clean, topic-based search queries for a photo (max 5).

    If the student names a question number («فقط سوال ۳»), that question's
    topic/summary becomes the whole query set. Otherwise each vision `topic`
    is its own query, followed by the de-officed reading query and, for a
    photographed textbook page, its own first 300 characters.
    """
    reading = reading or {}
    named = _NAMED_QUESTION_RE.search(_fold_reply(user_text))
    if named:
        wanted = named.group(1).lstrip("0") or "0"
        for q in reading.get("questions") or []:
            if isinstance(q, dict) and _question_number(q.get("num")) == wanted:
                focused = []
                for key in ("topic", "summary"):
                    cleaned = _clean_topic_query(q.get(key) or "")
                    if cleaned and cleaned not in focused:
                        focused.append(cleaned)
                if focused:
                    return focused[:5]
                break
    out: List[str] = []

    def add(value):
        cleaned = _clean_topic_query(value)
        if cleaned and cleaned not in out:
            out.append(cleaned)

    for topic in reading.get("topics") or []:
        add(topic)
    add(reading.get("query") or "")
    if reading.get("kind") == "textbook_page":
        page_text = (reading.get("data") or {}).get("text") or ""
        if str(page_text).strip():
            add(str(page_text).strip()[:300])
    return out[:5]


def _opener(subject: str) -> str:
    return (f"سلام! من معلم «{subject}» تو هستم. هر سؤالی از این درس داری بپرس تا از "
            "روی متن کتاب برایت توضیح بدهم.")


class TutorService:
    def __init__(self, repo: TutorRepository, rag: Optional[TutorRagService] = None,
                 memory: Optional[TutorMemory] = None, *,
                 primary_provider=None, primary_search_fn=None,
                 primary_query_embedder=None):
        self.repo = repo
        self.rag = rag or TutorRagService()
        self.memory = memory or get_tutor_memory(repo)
        self.primary_provider = primary_provider
        self.primary_search_fn = primary_search_fn
        self.primary_query_embedder = primary_query_embedder

    # ---- subjects -----------------------------------------------------------
    def subjects(self, user: Optional[User] = None) -> List[SubjectInfo]:
        """All known subjects with an availability flag. `available` is true only
        when the corpus actually has >=1 book of that subject; `for_learner`
        when one of them is in `user`'s own grade and رشته."""
        from backend.app.services.primary.access import (
            SUBJECT_LABELS, primary_grade_of, subject_ready,
        )
        user_grade = primary_grade_of(user)
        if user_grade is not None:
            caps_info = None
            try:
                from backend.app.services.primary.access import (
                    capabilities, load_primary_release,
                )
                caps_info = capabilities(user)
                release = load_primary_release() if caps_info.get("primary_active") else None
            except Exception:  # noqa: BLE001
                release = None
            if not caps_info or not caps_info.get("primary_active") or release is None:
                return []
            out = []
            for subject_id, label in SUBJECT_LABELS.items():
                ready = subject_ready(release, user_grade, subject_id)
                if ready:
                    out.append(SubjectInfo(subject=label, subject_en=subject_id,
                                           available=True, for_learner=True))
            return out
        avail = set(CFG.get_available_subjects())
        grade = getattr(user, "grade", None)
        field = getattr(user, "field", None)
        return [SubjectInfo(subject=s["subject"], subject_en=s["subject_en"],
                            available=s["subject"] in avail,
                            for_learner=is_learner_subject(s["subject"], grade, field))
                for s in CFG.SUBJECTS]

    def choose_subject(self, user: Optional[User], text: str, *,
                       manual: Optional[str] = None,
                       current: Optional[str] = None,
                       decide_fn=None):
        """Route free text/OCR caption to an allowed subject via Jev or manual override."""
        from backend.app.services.tutor_subject import choose_subject as _choose_subject
        return _choose_subject(
            text,
            self.subjects(user),
            manual=manual,
            current=current,
            decide_fn=decide_fn,
        )

    def _resolve_subject(self, token: str) -> dict:
        """Normalize any subject token (Persian/english/collection) to its record
        and validate it against the available corpus. Raises a structured error
        for unknown or unavailable subjects — we never open a chat we can't
        ground in a real textbook."""
        rec = CFG.get_subject_record(token)
        if not rec:
            raise bad_request("درس انتخاب‌شده معتبر نیست.", {"field": "subject"})
        if rec["subject"] not in set(CFG.get_available_subjects()):
            raise APIError(400, "SUBJECT_UNAVAILABLE",
                           f"برای درس «{rec['subject']}» هنوز کتابی در دسترس نیست.",
                           {"field": "subject"})
        return rec

    # ---- sessions -----------------------------------------------------------
    def open_session(self, user: User, subject_token: str) -> TutorSession:
        """Open a conversation for this subject: reuse the user's newest EMPTY
        one, otherwise create a new one.

        Not get-or-create-per-subject any more — a student may hold many chats
        per subject. Reusing the empty one keeps «گفتگوی جدید» idempotent, so
        three curious taps don't leave three blank rows in the history list.
        """
        from backend.app.services.primary.access import (
            primary_grade_of, resolve_scope, SUBJECT_LABELS,
        )
        if primary_grade_of(user) is not None:
            scope = resolve_scope(user, subject_token)
            label = SUBJECT_LABELS.get(scope.subject_id, scope.subject_id)
            scoped = scope.to_dict()
            empty = self.repo.latest_empty_session(
                user.id, label, primary_scope=scoped)
            if empty is not None:
                return empty
            return self.repo.create_session(
                user_id=user.id, subject=label, subject_en=scope.subject_id,
                primary_scope=scoped)
        rec = self._resolve_subject(subject_token)
        empty = self.repo.latest_empty_session(user.id, rec["subject"])
        if empty is not None:
            return empty
        return self.repo.create_session(
            user_id=user.id, subject=rec["subject"],
            subject_en=rec["subject_en"])

    def list_sessions(self, user: User, *, subject: Optional[str] = None,
                      q: Optional[str] = None, limit: int = 50,
                      offset: int = 0) -> List[ChatSession]:
        """History rows for the chat list. A `subject` token is normalized the
        same way a new chat's is, so the filter accepts «chemistry» too."""
        subject_label = self._resolve_subject(subject)["subject"] if subject else None
        rows = self.repo.list_sessions(user.id, subject=subject_label, q=q,
                                       limit=limit, offset=offset)
        return [self.session_out(r.session, r.message_count, r.last_text)
                for r in rows]

    def delete_session(self, user: User, session_id: str) -> None:
        """Delete one owned conversation. A roadmap built from it survives —
        `linked_roadmap_id` is a plain string, not a foreign key, and the
        student's roadmap shouldn't vanish because they tidied their chats."""
        session = self._owned_session(user, session_id)
        max_rev = int(getattr(session, "subject_revision", 0) or 0)
        self.repo.delete_session(session)
        try:
            self.memory.forget_session(session_id, max_revision=max_rev)
        except TypeError:
            self.memory.forget_session(session_id)

    def _owned_session(self, user: User, session_id: str) -> TutorSession:
        s = self.repo.get_session(session_id)
        if s is None or s.user_id != user.id:
            # 404 (not 403) so we never leak another user's session ids
            raise not_found("SESSION_NOT_FOUND", "گفتگو یافت نشد.")
        return s

    def _ensure_title(self, session: TutorSession, text: str,
                      background_tasks=None) -> None:
        """Title a chat from its FIRST user message, once. Later messages leave
        it alone — the title names the conversation's opening question, and a
        chat renaming itself as the student types would be disorienting."""
        if session.title:
            return
        self.repo.set_title(session.id, fallback_title(text))
        if background_tasks is not None:
            background_tasks.add_task(generate_title, session.id, text)

    # ---- Primary V2 isolation ------------------------------------------------
    def _primary_scope_for_session(self, user: User, s: TutorSession):
        """Return the validated Primary scope for a primary session, None for V1.

        Mirrors «profile/scope changed -> old chat readable, continuation needs
        a fresh chat»: mismatches raise 409 before any planner/memory/retrieval
        or billing work.
        """
        from backend.app.services.primary.access import (
            PrimaryDomainError, primary_grade_of, resolve_scope, user_allowed,
        )
        stored = s.primary_scope
        user_grade = primary_grade_of(user)
        if stored is not None:
            if user_grade is None:
                raise APIError(409, "PRIMARY_SCOPE_MISMATCH",
                               "این گفتگو مربوط به پایه دبستان است؛ لطفاً گفتگوی تازه باز کن.")
            current = resolve_scope(user, stored.get("subject_id"))
            current_dict = current.to_dict() if current is not None else None
            expected = {k: stored.get(k) for k in
                        ("grade", "book_id", "subject_id", "release_id")}
            if current_dict != expected:
                raise APIError(409, "PRIMARY_SCOPE_MISMATCH",
                               "پایه یا کتاب تغییر کرده است؛ لطفاً گفتگوی تازه باز کن.")
            return current
        if user_grade is not None:
            if not settings.PRIMARY_V2_ENABLED:
                raise PrimaryDomainError("PRIMARY_DISABLED", 403,
                                         "قابلیت پایه‌های دبستان در حال حاضر فعال نیست.")
            raise APIError(409, "PRIMARY_SCOPE_MISMATCH",
                           "این گفتگو مربوط به دبیرستان است؛ لطفاً گفتگوی تازه باز کن.")
        return None

    def validate_session_access(self, user: User, session_id: str, *, allow_unassigned=False):
        """Ownership + scope check used by routes BEFORE reserving any credit."""
        from backend.app.services.tutor_scope import UNASSIGNED_SUBJECT

        s = self._owned_session(user, session_id)
        # A greeting has no book yet. Only turn routing and subject selection
        # can bind it to a validated scope. Legacy routes require a real book.
        if s.subject_en == UNASSIGNED_SUBJECT:
            if not allow_unassigned:
                raise APIError(409, "SUBJECT_REQUIRED", "اول درس گفتگو رو انتخاب کن.")
            return s, None
        scope = self._primary_scope_for_session(user, s)
        return s, scope

    def _make_primary_tutor(self, scope, *, learning_enabled: bool):
        from backend.app.services.primary.access import load_primary_release
        from backend.app.services.primary.tutor import PrimaryTutor
        release = load_primary_release()
        return PrimaryTutor(
            release, provider=self.primary_provider,
            search_fn=self.primary_search_fn,
            query_embedder=self.primary_query_embedder,
            learning_enabled=bool(learning_enabled and settings.PRIMARY_V2_LEARNING_ENABLED),
        )

    def _segment_rev(self, session_id: str) -> int:
        s = self.repo.get_session(session_id)
        return int(getattr(s, "subject_revision", 0) or 0) if s is not None else 0

    def _memory_key(self, session_id: str, revision: Optional[int] = None) -> str:
        from backend.app.services.tutor_scope import memory_scope_key
        rev = self._segment_rev(session_id) if revision is None else int(revision or 0)
        return memory_scope_key(session_id, rev)

    def _segment_messages(self, session_id: str, revision: Optional[int] = None):
        rev = self._segment_rev(session_id) if revision is None else int(revision or 0)
        try:
            return self.repo.list_messages(session_id, subject_revision=rev) or []
        except TypeError:
            return self.repo.list_messages(session_id) or []

    def _primary_context(self, session_id: str, text: str, *,
                         revision: Optional[int] = None):
        """(history, notes) for a primary turn, both from the conversation
        memory — same contract as the V1 path's `_context_for`."""
        scope_key = self._memory_key(session_id, revision)
        history = self.memory.recent(scope_key, MAX_HISTORY_TURNS)
        notes = self.memory.recall(scope_key, text, MAX_HISTORY_TURNS) if text else []
        return history, notes

    @staticmethod
    def _primary_decision(clean: str, history, notes, scope) -> dict:
        """Model-classified turn routing, mirroring V1's `_plan_turn`: a router
        outage with history is a 503 SERVICE_BUSY, not a silent textbook
        search of a follow-up."""
        from backend.app.services.primary.access import SUBJECT_LABELS, GRADE_LABELS
        try:
            return classify_primary_intent(
                clean, history=history, notes=notes,
                subject=SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
                grade=GRADE_LABELS.get(str(scope.grade), str(scope.grade)),
                book=scope.book_id)
        except PrimaryPlannerUnavailable as e:
            log.warning("primary turn router unavailable, reporting busy: %s", e)
            raise service_busy(e.user_message) from e

    def _primary_answer_turn(self, session_id: str, scope, clean: str, history,
                             notes, decision: Optional[dict] = None):
        """Route one primary turn the way V1 does: follow-ups answer from the
        chat history, greetings/other subjects/roadmap requests get a warm
        guard reply, a quiz request builds from the last answer's sources, and
        only real textbook questions reach retrieval."""
        decision = decision or self._primary_decision(clean, history, notes, scope)
        tutor = self._make_primary_tutor(
            scope, learning_enabled=settings.PRIMARY_V2_LEARNING_ENABLED)
        intent = decision.get("intent")
        if intent == "followup":
            ans = tutor.direct_answer(scope, {"text": clean, "history": history,
                                              "notes": notes})
        elif intent == "unrelated":
            ans = tutor.guard_answer(scope, "unrelated", question=clean)
        elif intent == "off_subject":
            ans = tutor.guard_answer(scope, "off_subject", question=clean)
        elif intent == "roadmap_request":
            ans = tutor.guard_answer(scope, "roadmap_request", question=clean)
        elif intent == "quiz_request":
            sources, fallback_topic = self._quiz_context(session_id)
            topic = str((decision or {}).get("topic") or "").strip() or fallback_topic
            ans = tutor.quiz_reply(
                scope, sources,
                difficulty=decision.get("difficulty") or "medium",
                topic=topic)
        else:
            ans = tutor.answer(scope, {
                "text": clean,
                "query": decision.get("standalone_query") or clean,
                "history": history, "notes": notes})
        return decision, ans

    def _persist_primary_answer(self, user, s, scope, clean, ans, voice_id,
                                background_tasks):
        from backend.app.services.primary.access import SUBJECT_LABELS
        learning = bool(settings.PRIMARY_V2_LEARNING_ENABLED)
        suggestion = None
        suggestion_status = None
        if learning and ans.roadmap_suggestion:
            suggestion = dict(ans.roadmap_suggestion)
            suggestion["subject"] = suggestion.get("subject") or SUBJECT_LABELS.get(
                scope.subject_id, scope.subject_id)
            suggestion["status"] = "pending"
            suggestion_status = "pending"
        user_row = self.repo.add_message(
            session_id=s.id, author="user", text=clean)
        self._link_voice_if_set(voice_id, user_row)
        self._ensure_title(s, clean, None)
        ai_row = self.repo.add_message(
            session_id=s.id, author="ai", text=ans.text,
            grounding_status=ans.grounding_status,
            answer_meta=ans.answer_meta, evidence=ans.evidence,
            next_actions=ans.next_actions,
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=suggestion_status,
            quiz=ans.quiz, quiz_status="asked" if ans.quiz else None)
        self._remember_pair(s.id, clean, ans.text)
        return self._msg_out(user_row), self._msg_out(ai_row)

    def _post_primary_image_message(self, user, s, scope, clean, attachment_id,
                                    background_tasks, voice_id=None):
        from backend.app.services.image_reading_service import ImageReadingService
        attachment = self.repo.get_attachment(attachment_id)
        if attachment is None or attachment.user_id != user.id:
            raise APIError(404, "ATTACHMENT_NOT_FOUND", "فایل تصویر یافت نشد.")
        if attachment.message_id is not None:
            raise APIError(409, "ATTACHMENT_ALREADY_USED", "این تصویر قبلاً ارسال شده است.")
        self._validate_voice(user, voice_id)
        reading = ImageReadingService().read_primary(attachment, scope, clean)
        user_row = self.repo.add_message(session_id=s.id, author="user", text=clean)
        self.repo.link_attachment(attachment_id, user_row.id)
        self._link_voice_if_set(voice_id, user_row)
        self._ensure_title(s, clean or reading.get("reading") or "", None)
        if reading.get("action") == "clarify":
            ai_row = self.repo.add_message(
                session_id=s.id, author="ai",
                text="این تصویر به نظر مربوط به پایه یا درس دیگری است. "
                     "لطفاً تصویری از کتاب پایه و درس همین گفتگو بفرست.",
                grounding_status="clarify",
                answer_meta={"question_type": "image", "depth": "brief",
                             "grounding_status": "clarify", "mode": "primary_image"},
                evidence={"sources": []},
                image_reading=reading, image_reading_status="skipped")
            return self._msg_out(user_row), self._msg_out(ai_row)
        ai_row = self.repo.add_message(
            session_id=s.id, author="ai",
            text=self._reading_card_text(reading),
            image_reading=reading, image_reading_status="pending")
        return self._msg_out(user_row), self._msg_out(ai_row)

    def _answer_primary_from_reading(self, user, s, scope, reading, user_row,
                                     background_tasks, *, caption_text="",
                                     focus_instruction=""):
        from backend.app.services.primary.access import SUBJECT_LABELS
        from backend.app.services.primary.tutor import PrimaryTutor
        parts = []
        if caption_text.strip():
            parts.append(caption_text.strip())
        if focus_instruction.strip():
            parts.append(focus_instruction.strip())
        parts.append(f"محتوای تصویر: {reading.get('reading', '')}")
        if reading.get("query"):
            parts.append(str(reading.get("query")))
        quoted = "، ".join(reading.get("verbatim") or [])
        if quoted:
            parts.append(f"داده‌های تصویر: {quoted}")
        question = "\n".join(p for p in parts if p)
        if reading.get("action") == "clarify":
            ai_row = self.repo.add_message(
                session_id=s.id, author="ai",
                text="خواندن تصویر با پایه یا درس این گفتگو هماهنگ نیست؛ "
                     "لطفاً پایه و درس درست را مشخص کن.",
                grounding_status="clarify",
                answer_meta={"question_type": "image", "depth": "brief",
                             "grounding_status": "clarify", "mode": "primary_image"},
                evidence={"sources": []})
            return self._msg_out(user_row), self._msg_out(ai_row)
        history = [{"author": r.author, "text": r.text}
                   for r in (self.repo.list_messages(s.id) or [])[-12:]
                   if r.id != (user_row.id if user_row is not None else None)]
        tutor = self._make_primary_tutor(
            scope, learning_enabled=settings.PRIMARY_V2_LEARNING_ENABLED)
        ans = tutor.answer(scope, {"text": question, "history": history})
        learning = bool(settings.PRIMARY_V2_LEARNING_ENABLED)
        suggestion = None
        suggestion_status = None
        if learning and ans.roadmap_suggestion:
            suggestion = dict(ans.roadmap_suggestion)
            suggestion["subject"] = suggestion.get("subject") or SUBJECT_LABELS.get(
                scope.subject_id, scope.subject_id)
            suggestion["status"] = "pending"
            suggestion_status = "pending"
        ai_row = self.repo.add_message(
            session_id=s.id, author="ai", text=ans.text,
            grounding_status=ans.grounding_status,
            answer_meta={**(ans.answer_meta or {}), "mode": "primary_image"},
            evidence=ans.evidence, next_actions=ans.next_actions,
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=suggestion_status)
        self._remember_pair(
            s.id, user_row.text if user_row is not None else "", ans.text)
        return self._msg_out(user_row), self._msg_out(ai_row)

    def _confirm_primary_reading(self, user, s, scope, message_id,
                                 background_tasks):
        from backend.app.services.image_reading_service import ImageReadingService
        m = self.repo.get_message(message_id)
        if m is None or m.session_id != s.id or not m.image_reading:
            raise not_found("READING_NOT_FOUND", "خوانش تصویر یافت نشد.")
        if m.image_reading_status != "pending":
            raise APIError(409, "READING_NOT_PENDING",
                           "این خوانش دیگر در انتظار تأیید نیست.")
        if m.image_reading.get("action") == "clarify":
            raise APIError(400, "IMAGE_READING_CONFLICT",
                           "خوانش این تصویر با پایه یا درس گفتگو هماهنگ نیست.")
        self.repo.set_image_reading(message_id, None, "confirmed")
        caption = self._caption_for(s.id, m)
        caption_text = caption.text if caption is not None else ""
        return self._answer_primary_from_reading(
            user, s, scope, m.image_reading, caption, background_tasks,
            caption_text=caption_text)

    def _post_primary_message(self, user, s, scope, clean, voice_id,
                              background_tasks, attachment_id=None):
        from backend.app.services.image_reading_service import ImageReadingService
        if not clean and not attachment_id:
            raise bad_request("پیام خالی است.", {"field": "text"})
        self._validate_voice(user, voice_id)
        if attachment_id:
            return self._post_primary_image_message(
                user, s, scope, clean, attachment_id, background_tasks,
                voice_id=voice_id)
        # an open quiz claims the next message BEFORE any classification
        graded = self._grade_pending_quiz(s.id, clean, voice_id=voice_id)
        if graded is not None:
            return graded
        # a pending image card claims the next text reply (confirm or correct)
        pending = self._pending_reading(s.id)
        if pending is not None:
            if _classify_pending_reading_reply(
                    clean, pending.image_reading) == "confirm":
                caption = self._caption_for(s.id, pending)
                caption_text = caption.text if caption is not None else ""
                self.repo.set_image_reading(pending.id, None, "confirmed")
                user_row = self.repo.add_message(session_id=s.id, author="user", text=clean)
                self._link_voice_if_set(voice_id, user_row)
                return self._answer_primary_from_reading(
                    user, s, scope, pending.image_reading, user_row,
                    background_tasks, caption_text=caption_text,
                    focus_instruction=clean)
            revised = ImageReadingService().revise_primary(
                pending.image_reading, clean, scope)
            self.repo.set_image_reading(pending.id, revised, "corrected")
            user_row = self.repo.add_message(session_id=s.id, author="user", text=clean)
            self._link_voice_if_set(voice_id, user_row)
            return self._answer_primary_from_reading(
                user, s, scope, revised, user_row, background_tasks)
        history, notes = self._primary_context(s.id, clean)
        decision = self._primary_decision(clean, history, notes, scope)
        _, ans = self._primary_answer_turn(s.id, scope, clean, history, notes,
                                           decision=decision)
        return self._persist_primary_answer(user, s, scope, clean, ans,
                                            voice_id, background_tasks)

    def _post_primary_stream(self, user, s, scope, clean, voice_id,
                             background_tasks):
        if not clean:
            yield {"event": "done", "user": None, "ai": None}
            return
        self._validate_voice(user, voice_id)
        # an open quiz claims the next message BEFORE any classification
        graded = self._grade_pending_quiz(s.id, clean, voice_id=voice_id)
        if graded is not None:
            user_out, ai_out = graded
            yield {"event": "status", "phase": "checking"}
            yield {"event": "token", "delta": ai_out.text}
            yield {"event": "done", "user": user_out.model_dump(),
                   "ai": ai_out.model_dump()}
            return
        yield {"event": "status", "phase": "understanding"}
        history, notes = self._primary_context(s.id, clean)
        decision = self._primary_decision(clean, history, notes, scope)
        if decision.get("intent") == "rag_question":
            yield {"event": "status", "phase": "searching"}
        elif decision.get("intent") == "followup":
            yield {"event": "status", "phase": "thinking"}
        elif decision.get("intent") == "quiz_request":
            yield {"event": "status", "phase": "quizzing"}
        # buffered: the turn completes retrieval + citation validation first
        _, ans = self._primary_answer_turn(s.id, scope, clean, history, notes,
                                           decision=decision)
        yield {"event": "status", "phase": "writing"}
        user_out, ai_out = self._persist_primary_answer(
            user, s, scope, clean, ans, voice_id, background_tasks)
        yield {"event": "token", "delta": ans.text}
        yield {"event": "done", "user": user_out.model_dump(),
               "ai": ai_out.model_dump()}

    # ---- messages -----------------------------------------------------------
    def list_messages(self, user: User, session_id: str) -> List[ChatMessage]:
        s = self._owned_session(user, session_id)
        rows = self.repo.list_messages(session_id)
        if not rows:
            # seed an ephemeral, subject-scoped opener when the chat is empty
            opener = self._exam_opener(s) or _opener(s.subject)
            return [ChatMessage(author="ai", text=opener, session_id=session_id)]
        # batched: one query for every row's attachment, not one per row
        return self.repo.to_chat_messages(rows)

    @staticmethod
    def _plan_turn(clean: str, history, subject: str, notes=None) -> dict:
        """Classify the turn; a planner outage becomes a 503 SERVICE_BUSY.

        Raised before anything is persisted, so the learner's message is not
        saved either: the stream route sends an `error` event (the frontend puts
        the text back in the composer) and the plain route answers 503 without
        charging the quota. See `PlannerUnavailable` for why this is not
        silently turned into a textbook search (RAG-006).
        """
        try:
            return classify_intent(clean, history=history, subject=subject,
                                   **TutorService._notes_kw(notes))
        except PlannerUnavailable as e:
            log.warning("turn planner unavailable, reporting busy: %s", e)
            raise service_busy(e.user_message) from e

    def _context_for(self, session_id: str, text: str, *,
                     revision: Optional[int] = None):
        """(history, notes) for a turn, both from the conversation memory.

        `history` is the last MAX_HISTORY_TURNS messages, oldest first, so
        follow-ups like «توضیح ساده‌تر بده» see the answer they refer to.
        `notes` are facts from earlier in the chat than that window reaches."""
        scope_key = self._memory_key(session_id, revision)
        history = self.memory.recent(scope_key, MAX_HISTORY_TURNS)
        notes = self.memory.recall(scope_key, text, MAX_HISTORY_TURNS) if text else []
        exam_note = self._exam_note(session_id)
        if exam_note:
            # the router, both answer builders and the image path all read notes
            notes = [exam_note, *notes]
        return history, notes

    # ---- chats bound to a final-exam question ----------------------------------
    def _exam_note(self, session_id: str) -> Optional[str]:
        s = self.repo.get_session(session_id)
        if s is None or not s.final_exam_question_id:
            return None
        from backend.app.services.final_exam_service import chat_context
        return chat_context(self.repo.db, s.final_exam_attempt_id, s.final_exam_question_id)

    def _exam_opener(self, s: TutorSession) -> Optional[str]:
        if not s.final_exam_question_id:
            return None
        from backend.app.services.final_exam_service import chat_opener
        return chat_opener(self.repo.db, s.final_exam_attempt_id, s.final_exam_question_id)

    # Intents an exam chat answers from the question itself, not the books.
    # quiz_request too: the quiz builder needs the last answer's book sources,
    # which a direct answer never has.
    _EXAM_DIRECT_INTENTS = ("off_subject", "unrelated", "rag_question", "quiz_request")

    @staticmethod
    def _exam_intent(s: TutorSession, decision: dict) -> dict:
        """In an exam chat, «چرا جوابم غلط بود؟» is about the question in the
        note. Searching the books for it finds nothing and answers «not found»;
        the note (question, official answer, explanation) is what to answer
        from, so these turns take the direct path. A roadmap request keeps
        its own route."""
        if s.final_exam_question_id and decision.get("intent") in TutorService._EXAM_DIRECT_INTENTS:
            return {**decision, "intent": "followup"}
        return decision

    @staticmethod
    def _notes_kw(notes) -> dict:
        """`notes=` only when there are some, so callers that predate it keep
        working unchanged."""
        return {"notes": notes} if notes else {}

    def _remember_pair(self, session_id: str, user_text: Optional[str],
                       ai_text: str, *, revision: Optional[int] = None) -> None:
        """Every persisted exchange goes to the memory: both messages now (the
        next turn's `recent` must see them), fact extraction in the background."""
        scope_key = self._memory_key(session_id, revision)
        if user_text:
            self.memory.remember(scope_key, "user", user_text)
        self.memory.remember(scope_key, "assistant", ai_text)
        self.memory.extract(scope_key, user_text or "", ai_text)

    # Module-level deterministic helpers, also reachable on the class for
    # callers/tests that prefer `TutorService._...`.
    _classify_pending_reading_reply = staticmethod(_classify_pending_reading_reply)
    _retrieval_queries_for_reading = staticmethod(_retrieval_queries_for_reading)

    # ---- quick_check ---------------------------------------------------------
    _PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
    _OPTION_WORDS = {"اول": 1, "یکم": 1, "دوم": 2, "سوم": 3, "چهارم": 4,
                     "الف": 1, "ب": 2, "ج": 3, "د": 4, "یک": 1, "دو": 2,
                     "سه": 3, "چهار": 4}

    def _pending_quiz(self, session_id: str, *, revision: Optional[int] = None):
        """The newest AI message still waiting for an answer, or None.

        Only the LAST message counts: if the student asked something else in
        between, the quiz is stale and their message is an ordinary question.
        """
        rows = self._segment_messages(session_id, revision)
        for m in reversed(rows):
            if m.author != "ai":
                continue
            if m.quiz and m.quiz_status == "asked":
                return m
            return None            # the newest AI turn is not an open quiz
        return None

    def _pending_reading(self, session_id: str, *, revision: Optional[int] = None):
        """The newest AI message if it is still waiting on the student to confirm
        its image reading, else None. Mirrors `_pending_quiz`."""
        rows = self._segment_messages(session_id, revision)
        for m in reversed(rows):
            if m.author != "ai":
                continue
            if m.image_reading and m.image_reading_status == "pending":
                return m
            return None
        return None

    @classmethod
    def _parse_option(cls, text: str, option_count: int):
        """Map a student's reply to a 0-based option index, or None.

        Deterministic only: a digit, an ordinal word, or the option's own text.
        Anything else returns None and the message is handled as a normal turn —
        a student is always allowed to ask something instead of answering.
        """
        clean = " ".join(str(text or "").translate(cls._PERSIAN_DIGITS).split())
        if not clean:
            return None
        digits = re.findall(r"\d+", clean)
        if len(digits) == 1:
            n = int(digits[0])
            if 1 <= n <= option_count:
                return n - 1
        # Bare ordinal/letter, matched as a WHOLE TOKEN and only when the message
        # is short enough to be an answer. Substring matching would read «نهاد»
        # (an option's own text) as the letter «د», i.e. option 4.
        tokens = [t.strip("()[]«».,؛:") for t in clean.split()]
        if len(tokens) <= 3:
            for token in tokens:
                n = cls._OPTION_WORDS.get(token)
                if n is not None and n <= option_count:
                    return n - 1
        return None

    @classmethod
    def _match_option_text(cls, text: str, options):
        """Index of the option whose text the student typed verbatim, or None."""
        clean = " ".join(str(text or "").split())
        if not clean:
            return None
        normalized = [" ".join(str(o).split()) for o in options]
        for i, o in enumerate(normalized):          # exact match wins outright
            if o and clean == o:
                return i
        # then containment, but only when exactly ONE option matches — two
        # candidates means the reply is ambiguous and is not a usable answer
        loose = [i for i, o in enumerate(normalized)
                 if o and len(clean) > 2 and (clean in o or o in clean)]
        return loose[0] if len(loose) == 1 else None

    def _resolve_quiz_answer(self, pending, text: str):
        """The chosen option index for `text`, or None if this isn't an answer."""
        quiz = pending.quiz or {}
        options = quiz.get("options") or []
        if not options:
            return None
        # Option TEXT is checked first, then ordinals. An option can begin with a
        # number word — «دو اسبه آمدن» starts with «دو» ("two") — so parsing
        # ordinals first would score a student who typed the right answer as wrong.
        index = self._match_option_text(text, options)
        if index is None:
            index = self._parse_option(text, len(options))
        return index

    def _validate_voice(self, user: User, voice_id: str | None) -> None:
        if not voice_id:
            return
        voice = self.repo.get_voice(voice_id)
        if voice is None or voice.user_id != user.id:
            raise ValueError("voice not found")
        if voice.message_id is not None:
            raise ValueError("voice already used")

    def _link_voice_if_set(self, voice_id: str | None, user_row) -> None:
        if voice_id:
            self.repo.link_voice(voice_id, user_row.id)

    def _grade_pending_quiz(self, session_id: str, text: str,
                            voice_id: str | None = None):
        """Grade `text` against an open quiz, or return None if it isn't an answer.

        Returns the (user, ai) message pair so both callers can short-circuit.
        Grading is a comparison, not a generation: no LLM runs on this path, and
        the student's answer never reaches retrieval.
        """
        pending = self._pending_quiz(session_id)
        if pending is None:
            return None
        index = self._resolve_quiz_answer(pending, text)
        if index is None:
            # Not an answer — the student asked something else instead, which is
            # allowed. Close the quiz so it can't swallow a later message, and let
            # the normal pipeline handle this one.
            self.repo.set_quiz_status(pending.id, "skipped")
            return None
        quiz = dict(pending.quiz or {})
        reply = self.rag.grade_quiz(quiz, index)
        quiz["selected_index"] = index
        quiz["status"] = "answered"
        self.repo.set_quiz_status(pending.id, "answered")
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=text)
        self._link_voice_if_set(voice_id, user_row)
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=reply,
            grounding_status="quiz_result",
            answer_meta={"question_type": "quick_check", "depth": "brief",
                         "grounding_status": "quiz_result"},
            evidence={"sources": []},
            next_actions=[
                {"type": "quick_check", "label": "یک سؤال دیگر",
                 "prompt": "یک سؤال کوتاه از همین موضوع از من بپرس"},
                {"type": "harder_question", "label": "سؤال سخت‌تر",
                 "prompt": "یک سؤال کمی سخت‌تر از همین موضوع مطرح کن"},
            ],
            quiz=quiz, quiz_status="answered")
        self._remember_pair(session_id, text, ai_row.text)
        return self._msg_out(user_row), self._msg_out(ai_row)

    def post_message(self, user: User, session_id: str, text: str,
                     attachment_id: str | None = None,
                     voice_id: str | None = None,
                     background_tasks=None) -> Tuple[ChatMessage, ChatMessage]:
        """Classify the message's intent (follow-up vs standalone question vs
        roadmap request), then route accordingly. Generates the reply FIRST,
        then persists both messages atomically. On a provider failure nothing is
        stored, which keeps the frontend's optimistic-bubble rollback correct.

        An explicit roadmap request is persisted as a 'pending' suggestion,
        like any other: a build costs bamboo, so it starts only when the learner
        confirms the price through the accept route (which also charges it).
        Its `reason_code` is «user_request» so the frontend opens the price
        sheet straight away instead of asking «do you want one?» again."""
        s = self._owned_session(user, session_id)
        primary_scope = self._primary_scope_for_session(user, s)
        if primary_scope is not None:
            return self._post_primary_message(
                user, s, primary_scope, text.strip(), voice_id, background_tasks,
                attachment_id=attachment_id)
        self._validate_voice(user, voice_id)
        clean = text.strip()
        if attachment_id:
            return self._post_image_message(user, s, clean, attachment_id,
                                            background_tasks, voice_id=voice_id)
        # An open quiz claims the next message BEFORE any classification: the
        # student is answering, and routing «۲» or «نهاد» through retrieval is
        # exactly the failure this feature exists to remove.
        graded = self._grade_pending_quiz(session_id, clean, voice_id=voice_id)
        if graded is not None:
            return graded
        # A pending card claims the next message, exactly as an open quiz does.
        # No intent classification: the router's «followup» means a rephrase or
        # a simplification request, and a bare correction like «این آونگ است نه
        # فنر» classifies as a standalone question — which would skip the card
        # and answer the wrong topic, fluently and with sources. The student
        # dismisses a card they no longer want with the explicit skip endpoint
        # instead, so this branch never has to guess.
        pending_reading = self._pending_reading(session_id)
        if pending_reading is not None:
            return self._handle_pending_reading_reply(
                user, s, pending_reading, clean, background_tasks,
                voice_id=voice_id)
        history, notes = self._context_for(session_id, clean)
        decision = self._exam_intent(s, self._plan_turn(clean, history, s.subject, notes))
        intent = decision["intent"]
        if intent == "off_subject":
            # right kind of question, wrong subject -> redirect, no retrieval.
            result = self.rag.off_subject_reply(s.subject, decision.get("detected_subject"))
        elif intent == "unrelated":
            # not a textbook question at all -> say so, no retrieval.
            result = self.rag.unrelated_reply(s.subject, question=clean)
        elif intent == "followup":
            # follow-up / chitchat -> answer directly from history, no retrieval
            # (so bare «خیلی ساده توضیح بده» never hits the «not found» fallback).
            result = self.rag.direct_reply(s.subject, clean, history=history,
                                           plan=decision, **self._notes_kw(notes))
        elif intent == "roadmap_request":
            # explicit roadmap request -> acknowledge + schedule background build.
            # Never sent to the vector store (would find nothing -> «not found»).
            topic = decision.get("topic") or clean
            result = self.rag.roadmap_reply(s.subject, topic)
        elif intent == "quiz_request":
            # «ask ME a question» -> one MCQ from the newest grounded answer's
            # sources when that IS the previous turn; otherwise quiz_reply does
            # a fresh book search for the router's topic (never stale evidence).
            result = self._quiz_reply(user, s, decision, session_id)
        else:
            # standalone question -> RAG on the router's standalone rewrite when
            # available (turns «یک مثال بده» into «یک مثال از استوکیومتری بده»).
            query = decision.get("standalone_query") or clean
            # may raise RateLimitError / URLError -> mapped by the route
            # `query` is the router's standalone rewrite (what retrieval needs);
            # `original_text` is what the student actually typed, so the answer can
            # react to a false claim the rewrite stripped out.
            result = self.rag.generate_reply(s.subject, query, history=history,
                                             plan=decision, original_text=clean,
                                             grade=user.grade, field=user.field,
                                             **self._notes_kw(notes))
        result = self._decorate_result(result, decision)
        if intent == "followup" and not result.get("evidence", {}).get("sources"):
            result["evidence"] = self._latest_evidence(session_id)
        suggestion = self._suggestion_from(result, s.subject)
        if (suggestion and intent != "roadmap_request" and
                self._recent_roadmap_suggestion(session_id, suggestion["title"])):
            suggestion = None
        suggestion_status = self._suggestion_status(suggestion, intent)
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=clean)
        self._link_voice_if_set(voice_id, user_row)
        self._ensure_title(s, clean, background_tasks)
        quiz = result.get("quiz")
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=result["text"],
            grounding_status=result.get("grounding_status"),
            answer_meta=result.get("answer_meta"),
            evidence=result.get("evidence"),
            next_actions=result.get("next_actions"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=suggestion_status,
            quiz=quiz, quiz_status="asked" if quiz else None)
        self._remember_pair(session_id, clean, ai_row.text)
        return self._msg_out(user_row), self._msg_out(ai_row)

    def _post_image_message(self, user: User, s: TutorSession, clean: str,
                            attachment_id: str, background_tasks,
                            voice_id: str | None = None):
        """Read the image, then persist user message + pending reading together.

        Nothing is written before the reading succeeds: a provider failure must
        leave the conversation exactly as it was, so the frontend's optimistic
        bubble rolls back cleanly. That includes the pending quiz: retiring it
        is deferred until AFTER `read()` succeeds, so a foreign/reused/
        unreadable/rate-limited attachment leaves an open quiz exactly where it
        was — the student's next correct answer still gets graded, rather than
        routing through intent classification because we discarded the quiz on
        a request that ultimately wrote nothing.
        """
        attachment = self.repo.get_attachment(attachment_id)
        if attachment is None or attachment.user_id != user.id:
            raise ValueError("attachment not found")
        if attachment.message_id is not None:
            raise ValueError("attachment already used")
        reading = ImageReadingService().read(
            attachment, subject=s.subject, user_text=clean)

        # An image never grades a pending quiz — a photo is not an answer to a
        # multiple-choice question. Retire the quiz and treat the image as a
        # new question. Done only now, once the read has actually succeeded and
        # we know a message pair is about to be written.
        pending_quiz = self._pending_quiz(s.id)
        if pending_quiz is not None:
            self.repo.set_quiz_status(pending_quiz.id, "skipped")

        user_row = self.repo.add_message(
            session_id=s.id, author="user", text=clean)
        self.repo.link_attachment(attachment_id, user_row.id)
        self._link_voice_if_set(voice_id, user_row)
        self._ensure_title(s, clean or reading["reading"], background_tasks)
        ai_row = self.repo.add_message(
            session_id=s.id, author="ai",
            text=self._reading_card_text(reading),
            image_reading=reading, image_reading_status="pending")
        # the card's text carries what the image says — often the whole problem
        self._remember_pair(s.id, clean, ai_row.text)
        return self._msg_out(user_row), self._msg_out(ai_row)

    @staticmethod
    def _reading_card_text(reading: dict) -> str:
        """Plain-text fallback for the card, so history stays readable in any
        client that does not render `image_reading`."""
        quoted = "، ".join(reading.get("verbatim") or [])
        lines = [f"از تصویر خواندم: {reading['reading']}"]
        if quoted:
            lines.append(f"عیناً خواندم: {quoted}")
        topics = [str(t).strip() for t in (reading.get("topics") or [])
                  if str(t).strip()]
        if topics:
            lines.append(f"مبحث‌های تشخیص‌داده‌شده: {'، '.join(topics)}")
        lines.append("درست است؟ اگر جایی اشتباه است، همین‌جا بنویس.")
        return "\n\n".join(lines)

    def _handle_pending_reading_reply(self, user: User, s: TutorSession, pending,
                                      clean: str, background_tasks,
                                      voice_id: str | None = None):
        """Route a text reply to a pending card: a confirmation / teaching
        command confirms the card without touching the reading; only a real
        OCR correction rebuilds it through `revise_reading`."""
        if _classify_pending_reading_reply(
                clean, getattr(pending, "image_reading", None)) == "confirm":
            return self._confirm_reading_by_text(user, s, pending, clean,
                                                 background_tasks,
                                                 voice_id=voice_id)
        return self._apply_reading_correction(user, s, pending, clean,
                                              background_tasks,
                                              voice_id=voice_id)

    def _confirm_reading_by_text(self, user: User, s: TutorSession, pending,
                                 clean: str, background_tasks,
                                 voice_id: str | None = None):
        """The student typed «اره» / «حل کن» instead of tapping the confirm
        button. Confirm the card and treat their message as a focus instruction
        for the teaching reply — no second LLM call to revise the reading."""
        caption = self._caption_for(s.id, pending)
        caption_text = caption.text if caption is not None else ""
        self.repo.set_image_reading(pending.id, None, "confirmed")
        user_row = self.repo.add_message(session_id=s.id, author="user", text=clean)
        self._link_voice_if_set(voice_id, user_row)
        self.memory.remember(s.id, "user", clean)
        log.info("image reading confirmed by text (session=%s)", s.id)
        return self._answer_from_reading(
            user, s, pending.image_reading, user_row, background_tasks,
            caption_text=caption_text, focus_instruction=clean)

    def _apply_reading_correction(self, user: User, s: TutorSession, pending,
                                  clean: str, background_tasks,
                                  voice_id: str | None = None):
        """The student answered a pending reading card. Re-derive the whole
        reading from their correction — `query` included — then answer.

        Rebuilding `query` is the point. Updating only the display text would
        leave retrieval searching for whatever the model first misread, and the
        answer would come back fluent, sourced, and about the wrong topic.
        """
        revised = ImageReadingService().revise(
            pending.image_reading, clean, subject=s.subject)
        self.repo.set_image_reading(pending.id, revised, "corrected")
        user_row = self.repo.add_message(session_id=s.id, author="user", text=clean)
        self._link_voice_if_set(voice_id, user_row)
        # remembered now: the answer below reads `recent`, which must include it
        self.memory.remember(s.id, "user", clean)
        return self._answer_from_reading(user, s, revised, user_row,
                                         background_tasks)

    @staticmethod
    def _effective_question(reading: dict, user_text: str) -> str:
        """Turn a confirmed reading into the text the existing pipeline answers.

        This is the whole architecture in one function: after confirmation the
        image is gone and only text moves forward.
        """
        parts = []
        if user_text.strip():
            parts.append(user_text.strip())
        parts.append(f"محتوای تصویر: {reading.get('reading', '')}")
        quoted = "، ".join(reading.get("verbatim") or [])
        if quoted:
            parts.append(f"داده‌های خوانده‌شده از تصویر: {quoted}")
        data = reading.get("data") or {}
        if data:
            parts.append(f"جزئیات: {json.dumps(data, ensure_ascii=False)}")
        return "\n".join(parts)

    @staticmethod
    def _retrieval_query(reading: dict) -> str:
        """What retrieval searches for, per the spec's routing table.

        A photographed textbook page is the one case where the page's own text
        beats a keyword guess: it is literally corpus text, so matching it
        directly lands on the right chunks. Every other kind searches the
        concept keywords the reader derived.
        """
        if reading.get("kind") == "textbook_page":
            page_text = (reading.get("data") or {}).get("text") or ""
            if page_text.strip():
                return page_text.strip()
        return reading.get("query") or ""

    @staticmethod
    def _image_grade(reading: dict, text: str, subject: str,
                     profile_grade) -> Optional[str]:
        """Which grade's book the photo's topic is searched in.

        The reader's `grade_hint` wins over the profile (a grade-12 learner
        often sends a grade-10/11 test); `other` means a lower-grade sheet, so
        the whole subject is searched (grade=None); otherwise a grade named in
        the caption, then the learner's own grade.
        """
        hint = str((reading or {}).get("grade_hint") or "").strip()
        if hint == "other":
            return None
        if hint in {"10", "11", "12"}:
            return hint
        named = mentioned_grade(text or "", subject)
        if named:
            return named
        return normalize_grade(profile_grade) or profile_grade

    @staticmethod
    def _image_next_actions(reading: dict) -> List[dict]:
        """Follow-up chips suited to the sheet: a multi-question exam moves to
        the next question, a single question gets a similar worked example."""
        if len((reading or {}).get("questions") or []) >= 3:
            return [
                {"type": "next_question", "label": "بریم سؤال بعدی",
                 "prompt": "بریم سراغ سؤال بعدی؛ آن را هم کامل و گام‌به‌گام آموزش بده"},
                {"type": "simplify", "label": "ساده‌تر توضیح بده",
                 "prompt": "ساده‌تر توضیح بده"},
            ]
        return [
            {"type": "similar_exercise", "label": "یک مثال مشابه حل کن",
             "prompt": "یک مثال مشابه از همین مبحث حل کن و گام‌به‌گام توضیح بده"},
            {"type": "simplify", "label": "ساده‌تر توضیح بده",
             "prompt": "ساده‌تر توضیح بده"},
        ]

    def _answer_from_reading(self, user: User, s: TutorSession, reading: dict,
                             user_row, background_tasks, *,
                             caption_text: Optional[str] = None,
                             focus_instruction: str = ""):
        """Teach a confirmed reading through the dedicated image pipeline.

        Retrieval is topic-based (vision `topics`, not a generic query) with a
        smart grade; the teaching reply is never withheld for lacking a
        citation — it falls back to `grounding_status="direct"`.
        """
        caption = (caption_text if caption_text is not None
                   else (user_row.text if user_row else ""))
        question = self._effective_question(reading, caption)
        history, notes = self._context_for(s.id, question)
        if s.final_exam_question_id:
            # a photo of the learner's own answer: judged against the official
            # answer in the note — an empty book search would say «not found»
            result = self.rag.direct_reply(s.subject, question, history=history,
                                           plan=None, **self._notes_kw(notes))
        else:
            grade = self._image_grade(reading, question, s.subject, user.grade)
            queries = _retrieval_queries_for_reading(
                reading, f"{focus_instruction} {caption}".strip())
            if not queries:
                queries = [self._retrieval_query(reading) or question]
            rerank_q = queries[0] if queries else (reading.get("query") or question)
            result = self.rag.generate_image_teaching_reply(
                s.subject, reading, queries=queries, rerank_q=rerank_q,
                history=history, original_text=caption,
                focus_instruction=focus_instruction,
                grade=grade, field=user.field, **self._notes_kw(notes))
        result = self._decorate_result(result, {})
        if not s.final_exam_question_id:
            result["next_actions"] = self._image_next_actions(reading)
        ai_row = self.repo.add_message(
            session_id=s.id, author="ai", text=result["text"],
            grounding_status=result.get("grounding_status"),
            answer_meta=result.get("answer_meta"),
            evidence=result.get("evidence"),
            next_actions=result.get("next_actions"))
        # the student's side (caption or correction) is already remembered
        self.memory.remember(s.id, "assistant", ai_row.text)
        self.memory.extract(s.id, question, ai_row.text)
        return self._msg_out(user_row), self._msg_out(ai_row)

    def _caption_for(self, session_id: str, card: TutorMessage):
        """The user message that produced this specific reading card: the row
        immediately before IT, not simply the newest user row in the session.

        The two can diverge: `post_message` routes on `attachment_id` before
        the pending-reading fork runs, so a second image uploaded while an
        earlier card is still pending leaves BOTH cards pending. Confirming
        the first one would then pick up the second image's caption if we
        just grabbed the newest user row. Anchoring on the card's own position
        keeps this correct even in that case.
        """
        rows = self.repo.list_messages(session_id)
        # Search strictly before the card's own position. If the card isn't
        # found, or a same-timestamp tie put it first (no id tiebreaker in
        # list_messages' ORDER BY created_at), idx falls back to len(rows) —
        # i.e. search the whole list — rather than finding nothing.
        idx = next((i for i, r in enumerate(rows) if r.id == card.id), len(rows))
        for r in reversed(rows[:idx]):
            if r.author == "user":
                return r
        return next((r for r in reversed(rows) if r.author == "user"), None)

    def confirm_reading(self, user: User, session_id: str, message_id: str,
                        background_tasks=None):
        """The student said the reading is right. Answer from it."""
        s = self._owned_session(user, session_id)
        primary_scope = self._primary_scope_for_session(user, s)
        if primary_scope is not None:
            return self._confirm_primary_reading(
                user, s, primary_scope, message_id, background_tasks)
        m = self.repo.get_message(message_id)
        if m is None or m.session_id != s.id or not m.image_reading:
            raise ValueError("reading not found")
        if m.image_reading_status != "pending":
            raise ValueError("reading is not pending")
        self.repo.set_image_reading(message_id, None, "confirmed")
        user_row = self._caption_for(s.id, m)
        return self._answer_from_reading(user, s, m.image_reading, user_row,
                                         background_tasks)

    def skip_reading(self, user: User, session_id: str, message_id: str) -> None:
        """The student dropped the card without confirming it. Terminal."""
        s = self._owned_session(user, session_id)
        m = self.repo.get_message(message_id)
        if m is None or m.session_id != s.id or not m.image_reading:
            raise ValueError("reading not found")
        if m.image_reading_status == "pending":
            self.repo.set_image_reading(message_id, None, "skipped")

    @staticmethod
    def subject_mismatch(reading: dict, session_subject: str) -> str:
        """Persian note when the image looks like a different subject than the
        chat is locked to. Surfaced on the card so the student decides, rather
        than having retrieval quietly search the wrong corpus slice."""
        guess = (reading.get("subject") or "").strip()
        if guess and session_subject and guess != session_subject:
            return f"این تصویر به نظر «{guess}» است، نه «{session_subject}»."
        return ""

    def post_message_stream(self, user: User, session_id: str, text: str,
                            voice_id: str | None = None,
                            background_tasks=None):
        """Generator of semantic events (status/token/done). Streams the answer,
        then persists BOTH messages atomically once the stream completes —
        nothing is persisted if the provider fails mid-stream (the delta loop
        raises before the add_message calls run). Branches on intent exactly
        like post_message. For a roadmap request the background build is
        scheduled after the ack is fully streamed."""
        s = self._owned_session(user, session_id)
        primary_scope = self._primary_scope_for_session(user, s)
        if primary_scope is not None:
            yield from self._post_primary_stream(
                user, s, primary_scope, text.strip(), voice_id, background_tasks)
            return
        self._validate_voice(user, voice_id)
        clean = text.strip()
        # An open quiz claims the next message BEFORE any classification: the
        # student is answering, and routing «۲» or «نهاد» through retrieval is
        # exactly the failure this feature exists to remove.
        graded = self._grade_pending_quiz(session_id, clean, voice_id=voice_id)
        if graded is not None:
            user_out, ai_out = graded
            yield {"event": "status", "phase": "checking"}
            yield {"event": "token", "delta": ai_out.text}
            yield {"event": "done", "user": user_out.model_dump(),
                   "ai": ai_out.model_dump()}
            return
        # A pending card claims the next message here exactly as it does on
        # `post_message` — the guarantee is not scoped to one endpoint. The
        # normal chat composer sends through THIS route, so without this fork
        # a correction typed here would reach `classify_intent` as ordinary
        # text and answer the wrong topic, fluently and with sources, while
        # the card sits pending forever. Text-only revise, then answer through
        # the same shared path as post_message — emitted as a single token
        # chunk rather than restructured to stream token-by-token.
        pending_reading = self._pending_reading(session_id)
        if pending_reading is not None:
            yield {"event": "status", "phase": "checking"}
            user_out, ai_out = self._handle_pending_reading_reply(
                user, s, pending_reading, clean, background_tasks,
                voice_id=voice_id)
            yield {"event": "token", "delta": ai_out.text}
            yield {"event": "done", "user": user_out.model_dump(),
                   "ai": ai_out.model_dump()}
            return
        yield {"event": "status", "phase": "understanding"}
        # after the status, so a long chat's recall (one embedding) is not a
        # silent pause before the learner sees anything happen
        history, notes = self._context_for(session_id, clean)
        decision = self._exam_intent(s, self._plan_turn(clean, history, s.subject, notes))
        intent = decision["intent"]
        if intent == "off_subject":
            yield {"event": "status", "phase": "checking"}
            meta, deltas = self.rag.off_subject_reply_stream(
                s.subject, decision.get("detected_subject"))
        elif intent == "unrelated":
            yield {"event": "status", "phase": "checking"}
            meta, deltas = self.rag.unrelated_reply_stream(s.subject, question=clean)
        elif intent == "followup":
            yield {"event": "status", "phase": "thinking"}
            meta, deltas = self.rag.direct_reply_stream(
                s.subject, clean, history=history, plan=decision,
                **self._notes_kw(notes))
        elif intent == "roadmap_request":
            yield {"event": "status", "phase": "planning"}
            topic = decision.get("topic") or clean
            meta, deltas = self.rag.roadmap_reply_stream(s.subject, topic)
        elif intent == "quiz_request":
            # The question is generated as one JSON object, so there is nothing to
            # stream token by token — it is emitted as a single delta.
            yield {"event": "status", "phase": "quizzing"}
            meta = self._quiz_reply(user, s, decision, session_id)
            deltas = iter([meta["text"]])
        else:
            # «understanding» stays up while the question is rewritten; the RAG
            # service reports `searching` once the book search starts.
            query = decision.get("standalone_query") or clean
            meta, deltas = yield from self.rag.generate_reply_events(
                s.subject, query, history=history, plan=decision,
                original_text=clean, grade=user.grade, field=user.field,
                **self._notes_kw(notes))
            yield {"event": "status", "phase": "writing"}
        acc = []
        for d in deltas:                 # may raise RateLimitError / URLError -> route maps
            acc.append(d)
            yield {"event": "token", "delta": d}
        full = "".join(acc)
        if meta.get("grounding_status") == "grounded":
            n_sources = len(meta.get("evidence", {}).get("sources") or [])
            full = self.rag.ensure_source_references(full, n_sources)
            # Same rule as the non-streaming path: an uncited non-empty reply is
            # kept as `direct` with its sources cleared (never swapped out with
            # «پیدا نکردم» mid-chat); only an empty reply falls back to
            # `insufficient`.
            if not self.rag.has_source_reference(full, n_sources):
                full, meta = self.rag.demote_uncited(full, s.subject, meta)
            else:
                # Figures are placed on the finished text: streaming cannot know
                # where a paragraph ends when the figure's source is first cited.
                # The `done` bubble carries this text, so it appears in place.
                full = self.rag.attach_figures(
                    full, meta.get("evidence", {}).get("sources") or [])
        meta = self._decorate_result(meta, decision)
        if intent == "followup" and not meta.get("evidence", {}).get("sources"):
            meta["evidence"] = self._latest_evidence(session_id)
        suggestion = self._suggestion_from(meta, s.subject)
        if (suggestion and intent != "roadmap_request" and
                self._recent_roadmap_suggestion(session_id, suggestion["title"])):
            suggestion = None
        suggestion_status = self._suggestion_status(suggestion, intent)
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=clean)
        self._link_voice_if_set(voice_id, user_row)
        self._ensure_title(s, clean, background_tasks)
        quiz = meta.get("quiz")
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=full,
            grounding_status=meta.get("grounding_status"),
            answer_meta=meta.get("answer_meta"),
            evidence=meta.get("evidence"),
            next_actions=meta.get("next_actions"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=suggestion_status,
            quiz=quiz, quiz_status="asked" if quiz else None)
        # before `done`: a follow-up chip tapped the moment it renders must see this
        self._remember_pair(session_id, clean, ai_row.text)
        yield {"event": "done",
               "user": self._msg_out(user_row).model_dump(),
               "ai": self._msg_out(ai_row).model_dump()}

    @staticmethod
    def _suggestion_status(suggestion, intent: str):
        """Every suggestion starts 'pending' — an explicit request included.
        Building one costs bamboo, so it never starts without the learner
        confirming the price (POST …/accept-roadmap charges and builds). An
        explicit request is tagged «user_request» so the frontend opens the
        price sheet at once rather than asking whether they want one."""
        if not suggestion:
            return None
        if intent == "roadmap_request":
            suggestion["reason_code"] = "user_request"
        return "pending"

    @staticmethod
    def _suggestion_from(result: dict, subject: str):
        """Build a roadmap-suggestion dict when the reply was roadmap-worthy."""
        if result.get("roadmap_worthy") and result.get("roadmap_title"):
            return {
                "title": result["roadmap_title"],
                "subject": subject,
                "closing_line": result.get("roadmap_closing_line", ""),
                "reason_code": result.get("roadmap_reason_code", ""),
                "reason": result.get("roadmap_reason", ""),
            }
        return None

    @staticmethod
    def _decorate_result(result: dict, decision: dict) -> dict:
        """Attach planner-owned metadata without letting the answer LLM invent it."""
        result = dict(result)
        status = result.get("grounding_status") or ""
        original_meta = result.get("answer_meta") or {}
        withheld = original_meta.get("withheld")
        result["answer_meta"] = {
            "question_type": decision.get("question_type") or "conceptual",
            "depth": decision.get("answer_depth") or "standard",
            "grounding_status": status,
        }
        if original_meta.get("mode"):
            # e.g. "image_teaching": preserved so the image pipeline stays
            # countable apart from ordinary grounded turns
            result["answer_meta"]["mode"] = original_meta["mode"]
        if withheld:
            # set by TutorRagService.withhold_uncited; kept so a withheld answer
            # stays countable apart from a turn where retrieval found nothing
            result["answer_meta"]["withheld"] = withheld
        result.setdefault("evidence", {"sources": result.get("sources") or []})
        actions = []
        for action_type in decision.get("next_action_types") or []:
            config = _NEXT_ACTIONS.get(action_type)
            if not config or any(a["type"] == action_type for a in actions):
                continue
            label, prompt = config
            actions.append({"type": action_type, "label": label, "prompt": prompt})
            if len(actions) == 2:
                break
        if status in {"off_subject", "unrelated", "roadmap", "insufficient",
                      "quiz", "quiz_result", "quiz_unavailable"}:
            actions = []
        # The ask-me chips need textbook sources to build a question from, so they
        # are only offered on a turn that actually has some. Offering a button the
        # backend would have to refuse is worse than not offering it.
        if not (result.get("evidence") or {}).get("sources"):
            actions = [a for a in actions
                       if a["type"] not in {"quick_check", "harder_question"}]
        result["next_actions"] = actions

        roadmap = decision.get("roadmap") if isinstance(decision.get("roadmap"), dict) else {}
        result["roadmap_worthy"] = bool(roadmap.get("needed") and roadmap.get("title"))
        result["roadmap_title"] = str(roadmap.get("title") or "").strip()
        result["roadmap_reason_code"] = str(roadmap.get("reason_code") or "").strip()
        result["roadmap_reason"] = str(roadmap.get("reason") or "").strip()
        result["roadmap_closing_line"] = ""
        return result

    def _recent_roadmap_suggestion(self, session_id: str, title: str) -> bool:
        """Avoid repeatedly proposing the same topic in nearby turns."""
        normalized = " ".join((title or "").split()).casefold()
        if not normalized:
            return False
        for message in (self.repo.list_messages(session_id) or [])[-8:]:
            suggestion = message.roadmap_suggestion or {}
            previous = " ".join(str(suggestion.get("title") or "").split()).casefold()
            if previous == normalized:
                return True
        return False

    def _latest_evidence(self, session_id: str) -> dict:
        """Carry the latest textbook provenance into a pure restatement turn."""
        for message in reversed(self._segment_messages(session_id)):
            evidence = message.evidence or {}
            if message.author == "ai" and evidence.get("sources"):
                return evidence
        return {"sources": []}

    def _quiz_context(self, session_id: str, *, revision: Optional[int] = None):
        """(sources, fallback_topic) for a quiz from the book context that is
        still current — or ([], "") when the previous turns are not anchored to
        a book answer.

        Only the newest book-anchored AI turn counts (`grounded` answer or an
        earlier quiz question), and a quiz result/unavailable turn in between is
        part of the same quiz exchange so we may look past it. A direct/guard
        turn in between breaks the chain: its text may talk about something else
        the book never covered (e.g. an airline speed problem solved from the
        user's numbers), and older evidence — including what a follow-up reply
        inherited — would quiz the wrong topic. The router's `topic` + a fresh
        book search replace it.
        """
        rows = self._segment_messages(session_id, revision)
        for i in range(len(rows) - 1, -1, -1):
            message = rows[i]
            if message.author != "ai":
                continue
            if message.grounding_status in ("quiz_result", "quiz_unavailable"):
                continue
            if message.grounding_status not in ("grounded", "quiz"):
                return [], ""
            sources = list((message.evidence or {}).get("sources") or [])
            if not sources:
                return [], ""
            topic = ""
            for j in range(i - 1, -1, -1):
                if rows[j].author == "user":
                    topic = rows[j].text or ""
                    break
            return sources, topic
        return [], ""

    def _quiz_reply(self, user, s, decision: dict, session_id: str) -> dict:
        sources, fallback_topic = self._quiz_context(session_id)
        topic = str((decision or {}).get("topic") or "").strip() or fallback_topic
        return self.rag.quiz_reply(
            s.subject, sources,
            difficulty=decision.get("difficulty") or "medium",
            topic=topic,
            grade=getattr(user, "grade", None), field=getattr(user, "field", None))

    # ---- roadmap suggestion lifecycle --------------------------------------
    def accept_roadmap_suggestion(
        self, user: User, session_id: str, message_id: str,
    ) -> tuple[str, str, str]:
        """Validate session ownership, then delegate to RoadmapSuggestionService.
        Returns (title, subject, message_id) for the route to pass to the
        background task."""
        self._owned_session(user, session_id)      # ownership check (404 if not)
        from backend.app.services.roadmap_suggestion_service import (
            RoadmapSuggestionService)
        svc = RoadmapSuggestionService(self.repo)
        svc.accept(message_id, user.id)
        m = self.repo.get_message(message_id)
        sugg = m.roadmap_suggestion or {}
        return sugg.get("title", ""), sugg.get("subject", ""), message_id

    def decline_roadmap_suggestion(
        self, user: User, session_id: str, message_id: str,
    ) -> None:
        """Validate ownership, then delegate."""
        self._owned_session(user, session_id)
        from backend.app.services.roadmap_suggestion_service import (
            RoadmapSuggestionService)
        svc = RoadmapSuggestionService(self.repo)
        svc.decline(message_id, user.id)

    # ---- serializers --------------------------------------------------------
    def generate_teaching_bundle(self, user: User, session: TutorSession,
                                 questions, *, focus=None, reading_text=None,
                                 history=None, notes=None, llm_fn=None,
                                 mode: str = "teaching_v1"):
        """Generate strictly grounded TeachingV1 cards scoped to `session`."""
        from backend.app.services.teaching_generator import generate_teaching_bundle
        primary_tutor = None
        if getattr(session, "primary_scope", None):
            from ai.primary.scope import Scope
            scope = Scope(**{
                k: session.primary_scope[k]
                for k in ("grade", "book_id", "subject_id", "release_id")
            })
            primary_tutor = self._make_primary_tutor(
                scope, learning_enabled=settings.PRIMARY_V2_LEARNING_ENABLED
            )
        return generate_teaching_bundle(
            user=user,
            session=session,
            questions=questions,
            focus=focus,
            reading_text=reading_text,
            history=history,
            notes=notes,
            rag=self.rag,
            primary_tutor=primary_tutor,
            llm_fn=llm_fn,
            mode=mode,
        )

    def _msg_out(self, m: TutorMessage) -> ChatMessage:
        return self.repo.to_chat_message(m)

    @staticmethod
    def session_out(s: TutorSession, message_count: int = 0,
                    last_text: str = "") -> ChatSession:
        preview = " ".join((last_text or "").split())[:80]
        return ChatSession(
            id=s.id, subject=s.subject, subject_en=s.subject_en, title=s.title,
            primary_scope=getattr(s, "primary_scope", None),
            subject_revision=int(getattr(s, "subject_revision", 0) or 0),
            created_at=s.created_at.isoformat() if s.created_at else None,
            updated_at=s.updated_at.isoformat() if s.updated_at else None,
            message_count=message_count, last_message_preview=preview)
