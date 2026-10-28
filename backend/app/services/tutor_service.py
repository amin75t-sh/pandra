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
from typing import List, Optional, Tuple

from backend.app.errors import APIError, bad_request, not_found, service_busy
from backend.app.models.auth import User
from backend.app.models.tutor import TutorSession, TutorMessage
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.tutor import SubjectInfo, ChatSession, ChatMessage
from backend.app.services.image_reading_service import (
    ImageReadingService, ImageUnreadable)
from backend.app.services.tutor_memory import TutorMemory, get_tutor_memory
from backend.app.services.tutor_rag_service import TutorRagService
from backend.app.services.tutor_title_service import fallback_title, generate_title

import re

import ai.config as CFG
from ai.config.grades import is_learner_subject
from ai.rag.intent_router import PlannerUnavailable, classify as classify_intent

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


def _opener(subject: str) -> str:
    return (f"سلام! من معلم «{subject}» تو هستم. هر سؤالی از این درس داری بپرس تا از "
            "روی متن کتاب برایت توضیح بدهم.")


class TutorService:
    def __init__(self, repo: TutorRepository, rag: Optional[TutorRagService] = None,
                 memory: Optional[TutorMemory] = None):
        self.repo = repo
        self.rag = rag or TutorRagService()
        self.memory = memory or get_tutor_memory(repo)

    # ---- subjects -----------------------------------------------------------
    def subjects(self, user: Optional[User] = None) -> List[SubjectInfo]:
        """All known subjects with an availability flag. `available` is true only
        when the corpus actually has >=1 book of that subject; `for_learner`
        when one of them is in `user`'s own grade and رشته."""
        avail = set(CFG.get_available_subjects())
        grade = getattr(user, "grade", None)
        field = getattr(user, "field", None)
        return [SubjectInfo(subject=s["subject"], subject_en=s["subject_en"],
                            available=s["subject"] in avail,
                            for_learner=is_learner_subject(s["subject"], grade, field))
                for s in CFG.SUBJECTS]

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
        self.repo.delete_session(self._owned_session(user, session_id))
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

    def _context_for(self, session_id: str, text: str):
        """(history, notes) for a turn, both from the conversation memory.

        `history` is the last MAX_HISTORY_TURNS messages, oldest first, so
        follow-ups like «توضیح ساده‌تر بده» see the answer they refer to.
        `notes` are facts from earlier in the chat than that window reaches."""
        history = self.memory.recent(session_id, MAX_HISTORY_TURNS)
        notes = self.memory.recall(session_id, text, MAX_HISTORY_TURNS) if text else []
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
                       ai_text: str) -> None:
        """Every persisted exchange goes to the memory: both messages now (the
        next turn's `recent` must see them), fact extraction in the background."""
        if user_text:
            self.memory.remember(session_id, "user", user_text)
        self.memory.remember(session_id, "assistant", ai_text)
        self.memory.extract(session_id, user_text or "", ai_text)

    # ---- quick_check ---------------------------------------------------------
    _PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
    _OPTION_WORDS = {"اول": 1, "یکم": 1, "دوم": 2, "سوم": 3, "چهارم": 4,
                     "الف": 1, "ب": 2, "ج": 3, "د": 4, "یک": 1, "دو": 2,
                     "سه": 3, "چهار": 4}

    def _pending_quiz(self, session_id: str):
        """The newest AI message still waiting for an answer, or None.

        Only the LAST message counts: if the student asked something else in
        between, the quiz is stale and their message is an ordinary question.
        """
        rows = self.repo.list_messages(session_id) or []
        for m in reversed(rows):
            if m.author != "ai":
                continue
            if m.quiz and m.quiz_status == "asked":
                return m
            return None            # the newest AI turn is not an open quiz
        return None

    def _pending_reading(self, session_id: str):
        """The newest AI message if it is still waiting on the student to confirm
        its image reading, else None. Mirrors `_pending_quiz`."""
        rows = self.repo.list_messages(session_id)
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

    def _grade_pending_quiz(self, session_id: str, text: str):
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
                     background_tasks=None) -> Tuple[ChatMessage, ChatMessage]:
        """Classify the message's intent (follow-up vs standalone question vs
        roadmap request), then route accordingly. Generates the reply FIRST,
        then persists both messages atomically. On a provider failure nothing is
        stored, which keeps the frontend's optimistic-bubble rollback correct.

        For an explicit roadmap request the AI message is persisted with
        roadmap_suggestion_status='accepted' (the user asked, so skip the
        accept step) and the background build is scheduled via `background_tasks`
        (the FastAPI BackgroundTasks handle)."""
        s = self._owned_session(user, session_id)
        clean = text.strip()
        if attachment_id:
            return self._post_image_message(user, s, clean, attachment_id,
                                            background_tasks)
        # An open quiz claims the next message BEFORE any classification: the
        # student is answering, and routing «۲» or «نهاد» through retrieval is
        # exactly the failure this feature exists to remove.
        graded = self._grade_pending_quiz(session_id, clean)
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
            return self._apply_reading_correction(user, s, pending_reading, clean,
                                                  background_tasks)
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
            # «ask ME a question» -> build one from the sources the last answer
            # was grounded in. No retrieval: the student said «this topic», and
            # that topic is what was just taught.
            result = self.rag.quiz_reply(
                s.subject, self._latest_evidence(session_id).get("sources") or [],
                difficulty=decision.get("difficulty") or "medium",
                topic=self._latest_topic(session_id))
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
        # roadmap_request: the user explicitly asked, so jump straight to the
        # 'accepted' state (the frontend polls accepted -> created automatically).
        suggestion_status = None
        if suggestion:
            suggestion_status = "accepted" if intent == "roadmap_request" else "pending"
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=clean)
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
        # schedule the background build only for an explicit roadmap request
        if intent == "roadmap_request" and suggestion and background_tasks is not None:
            self._schedule_roadmap_build(background_tasks, ai_row.id, user.id,
                                         suggestion["title"], s.subject)
        return self._msg_out(user_row), self._msg_out(ai_row)

    def _post_image_message(self, user: User, s: TutorSession, clean: str,
                            attachment_id: str, background_tasks):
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
        lines.append("درست است؟ اگر جایی اشتباه است، همین‌جا بنویس.")
        return "\n\n".join(lines)

    def _apply_reading_correction(self, user: User, s: TutorSession, pending,
                                  clean: str, background_tasks):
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

    def _answer_from_reading(self, user: User, s: TutorSession, reading: dict,
                             user_row, background_tasks):
        """Answer a confirmed reading through the ordinary grounded path.

        Retrieval runs on `reading['query']`; the model additionally sees the
        image's own numbers via `original_text`. When retrieval comes back empty
        the existing «not found in the books» reply stands — an image is never a
        licence to answer ungrounded.
        """
        question = self._effective_question(reading, user_row.text if user_row else "")
        history, notes = self._context_for(s.id, question)
        if s.final_exam_question_id:
            # a photo of the learner's own answer: judged against the official
            # answer in the note — an empty book search would say «not found»
            result = self.rag.direct_reply(s.subject, question, history=history,
                                           plan=None, **self._notes_kw(notes))
        else:
            query = self._retrieval_query(reading) or question
            result = self.rag.generate_reply(s.subject, query, history=history,
                                             plan=None, original_text=question,
                                             grade=user.grade, field=user.field,
                                             **self._notes_kw(notes))
        result = self._decorate_result(result, {})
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
                            background_tasks=None):
        """Generator of semantic events (status/token/done). Streams the answer,
        then persists BOTH messages atomically once the stream completes —
        nothing is persisted if the provider fails mid-stream (the delta loop
        raises before the add_message calls run). Branches on intent exactly
        like post_message. For a roadmap request the background build is
        scheduled after the ack is fully streamed."""
        s = self._owned_session(user, session_id)
        clean = text.strip()
        # An open quiz claims the next message BEFORE any classification: the
        # student is answering, and routing «۲» or «نهاد» through retrieval is
        # exactly the failure this feature exists to remove.
        graded = self._grade_pending_quiz(session_id, clean)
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
            user_out, ai_out = self._apply_reading_correction(
                user, s, pending_reading, clean, background_tasks)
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
            meta = self.rag.quiz_reply(
                s.subject, self._latest_evidence(session_id).get("sources") or [],
                difficulty=decision.get("difficulty") or "medium",
                topic=self._latest_topic(session_id))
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
            # Same rule as the non-streaming path (RAG-001): an answer that cites
            # nothing is withheld. The learner saw it stream; the `done` event
            # below carries the replacement and the frontend swaps the bubble.
            if not self.rag.has_source_reference(full, n_sources):
                full, meta = self.rag.withhold_uncited(s.subject, meta)
        meta = self._decorate_result(meta, decision)
        if intent == "followup" and not meta.get("evidence", {}).get("sources"):
            meta["evidence"] = self._latest_evidence(session_id)
        suggestion = self._suggestion_from(meta, s.subject)
        if (suggestion and intent != "roadmap_request" and
                self._recent_roadmap_suggestion(session_id, suggestion["title"])):
            suggestion = None
        suggestion_status = None
        if suggestion:
            suggestion_status = "accepted" if intent == "roadmap_request" else "pending"
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=clean)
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
        if intent == "roadmap_request" and suggestion and background_tasks is not None:
            self._schedule_roadmap_build(background_tasks, ai_row.id, user.id,
                                         suggestion["title"], s.subject)
        yield {"event": "done",
               "user": self._msg_out(user_row).model_dump(),
               "ai": self._msg_out(ai_row).model_dump()}

    @staticmethod
    def _schedule_roadmap_build(background_tasks, message_id, user_id, title, subject):
        """Schedule the (slow) two-phase roadmap build as a background task —
        reusing RoadmapSuggestionService._build_roadmap, the same path the
        accept-button uses. The build opens its own DB session, persists the
        roadmap, links it to the message, and emits a Notification when ready;
        the frontend polls the message's suggestion status (accepted -> created)
        and surfaces the «مشاهده» link.

        `repo=None` is safe: _build_roadmap + _finalize_failure both open their
        own SessionLocal() and never touch the injected repo (the module itself
        constructs RoadmapSuggestionService(repo=None) as its singleton)."""
        from backend.app.services.roadmap_suggestion_service import (
            RoadmapSuggestionService)
        build_svc = RoadmapSuggestionService(repo=None)
        background_tasks.add_task(
            build_svc._build_roadmap, message_id, user_id, title, subject)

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
        withheld = (result.get("answer_meta") or {}).get("withheld")
        result["answer_meta"] = {
            "question_type": decision.get("question_type") or "conceptual",
            "depth": decision.get("answer_depth") or "standard",
            "grounding_status": status,
        }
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
        for message in reversed(self.repo.list_messages(session_id) or []):
            evidence = message.evidence or {}
            if message.author == "ai" and evidence.get("sources"):
                return evidence
        return {"sources": []}

    def _latest_topic(self, session_id: str) -> str:
        """The student's own words for the most recent grounded turn — the
        question that led to `_latest_evidence`'s sources.

        quiz_reply reuses those sources instead of re-retrieving, but a source
        chunk is a whole textbook page and can bundle several unrelated
        exercises (e.g. one page mixing a grammar drill with a literary-symbol
        question). Without this, the quiz model is free to pick any of them —
        seen live, a وابسته (grammar) discussion produced a quiz question about
        a character's symbolism from the same page. Passing the actual topic
        keeps quiz_reply scoped to what was being discussed, not just anything
        the sources happen to also contain.
        """
        messages = self.repo.list_messages(session_id) or []
        for i in range(len(messages) - 1, -1, -1):
            message = messages[i]
            evidence = message.evidence or {}
            if message.author != "ai" or not evidence.get("sources"):
                continue
            for j in range(i - 1, -1, -1):
                if messages[j].author == "user":
                    return messages[j].text or ""
            break
        return ""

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
    def _msg_out(self, m: TutorMessage) -> ChatMessage:
        return self.repo.to_chat_message(m)

    @staticmethod
    def session_out(s: TutorSession, message_count: int = 0,
                    last_text: str = "") -> ChatSession:
        preview = " ".join((last_text or "").split())[:80]
        return ChatSession(
            id=s.id, subject=s.subject, subject_en=s.subject_en, title=s.title,
            created_at=s.created_at.isoformat() if s.created_at else None,
            updated_at=s.updated_at.isoformat() if s.updated_at else None,
            message_count=message_count, last_message_preview=preview)
