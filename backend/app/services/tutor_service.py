#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tutor service — orchestrates the subject-scoped chat:
  validate/normalize subject -> get-or-create session -> persist messages
  -> delegate answer generation to the AI/RAG boundary.

The route layer only ever calls this service; it never touches the AI provider
directly (that lives behind TutorRagService).
"""
from typing import List, Optional, Tuple

from backend.app.errors import APIError, bad_request, not_found
from backend.app.models.auth import User
from backend.app.models.tutor import TutorSession, TutorMessage
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.tutor import SubjectInfo, ChatSession, ChatMessage
from backend.app.services.tutor_rag_service import TutorRagService

import ai.config as CFG
from ai.rag.intent_router import classify as classify_intent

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
    def __init__(self, repo: TutorRepository, rag: Optional[TutorRagService] = None):
        self.repo = repo
        self.rag = rag or TutorRagService()

    # ---- subjects -----------------------------------------------------------
    def subjects(self) -> List[SubjectInfo]:
        """All known subjects with an availability flag. `available` is true only
        when the corpus actually has >=1 book of that subject."""
        avail = set(CFG.get_available_subjects())
        return [SubjectInfo(subject=s["subject"], subject_en=s["subject_en"],
                            available=s["subject"] in avail)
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
    def get_or_create_session(self, user: User, subject_token: str) -> TutorSession:
        """Idempotent: reuse the user's existing session for this subject, or
        create one. Normalizes the subject to its Persian label first."""
        rec = self._resolve_subject(subject_token)
        existing = self.repo.get_session_by_user_subject(user.id, rec["subject"])
        if existing:
            return existing
        return self.repo.create_session(
            user_id=user.id, subject=rec["subject"],
            subject_en=rec["subject_en"], title=rec["subject"])

    def list_sessions(self, user: User) -> List[TutorSession]:
        return self.repo.list_sessions(user.id)

    def _owned_session(self, user: User, session_id: str) -> TutorSession:
        s = self.repo.get_session(session_id)
        if s is None or s.user_id != user.id:
            # 404 (not 403) so we never leak another user's session ids
            raise not_found("SESSION_NOT_FOUND", "گفتگو یافت نشد.")
        return s

    # ---- messages -----------------------------------------------------------
    def list_messages(self, user: User, session_id: str) -> List[ChatMessage]:
        s = self._owned_session(user, session_id)
        rows = self.repo.list_messages(session_id)
        if not rows:
            # seed an ephemeral, subject-scoped opener when the chat is empty
            return [ChatMessage(author="ai", text=_opener(s.subject),
                                session_id=session_id)]
        return [self._msg_out(m) for m in rows]

    def _history_for(self, session_id: str) -> List[dict]:
        """Recent prior turns as OpenAI-shaped chat messages (oldest first),
        capped to MAX_HISTORY_TURNS. The DB stores ``author`` as "user"|"ai";
        the chat API expects "user"|"assistant", so we remap. Used to give the
        model enough context to resolve follow-ups like «توضیح ساده‌تر بده»."""
        rows = (self.repo.list_messages(session_id) or [])[-MAX_HISTORY_TURNS:]
        return [{"role": ("assistant" if m.author == "ai" else "user"),
                 "content": m.text} for m in rows]

    def post_message(self, user: User, session_id: str,
                     text: str, background_tasks=None) -> Tuple[ChatMessage, ChatMessage]:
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
        history = self._history_for(session_id)
        decision = classify_intent(clean, history=history, subject=s.subject)
        intent = decision["intent"]
        if intent == "off_subject":
            # right kind of question, wrong subject -> redirect, no retrieval.
            result = self.rag.off_subject_reply(s.subject, decision.get("detected_subject"))
        elif intent == "unrelated":
            # not a textbook question at all -> say so, no retrieval.
            result = self.rag.unrelated_reply(s.subject)
        elif intent == "followup":
            # follow-up / chitchat -> answer directly from history, no retrieval
            # (so bare «خیلی ساده توضیح بده» never hits the «not found» fallback).
            result = self.rag.direct_reply(s.subject, clean, history=history,
                                           plan=decision)
        elif intent == "roadmap_request":
            # explicit roadmap request -> acknowledge + schedule background build.
            # Never sent to the vector store (would find nothing -> «not found»).
            topic = decision.get("topic") or clean
            result = self.rag.roadmap_reply(s.subject, topic)
        else:
            # standalone question -> RAG on the router's standalone rewrite when
            # available (turns «یک مثال بده» into «یک مثال از استوکیومتری بده»).
            query = decision.get("standalone_query") or clean
            # may raise RateLimitError / URLError -> mapped by the route
            result = self.rag.generate_reply(s.subject, query, history=history,
                                             plan=decision)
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
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=result["text"],
            grounding_status=result.get("grounding_status"),
            answer_meta=result.get("answer_meta"),
            evidence=result.get("evidence"),
            next_actions=result.get("next_actions"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=suggestion_status)
        # schedule the background build only for an explicit roadmap request
        if intent == "roadmap_request" and suggestion and background_tasks is not None:
            self._schedule_roadmap_build(background_tasks, ai_row.id, user.id,
                                         suggestion["title"], s.subject)
        return self._msg_out(user_row), self._msg_out(ai_row)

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
        history = self._history_for(session_id)
        decision = classify_intent(clean, history=history, subject=s.subject)
        intent = decision["intent"]
        if intent == "off_subject":
            yield {"event": "status", "phase": "checking"}
            meta, deltas = self.rag.off_subject_reply_stream(
                s.subject, decision.get("detected_subject"))
        elif intent == "unrelated":
            yield {"event": "status", "phase": "checking"}
            meta, deltas = self.rag.unrelated_reply_stream(s.subject)
        elif intent == "followup":
            yield {"event": "status", "phase": "thinking"}
            meta, deltas = self.rag.direct_reply_stream(
                s.subject, clean, history=history, plan=decision)
        elif intent == "roadmap_request":
            yield {"event": "status", "phase": "planning"}
            topic = decision.get("topic") or clean
            meta, deltas = self.rag.roadmap_reply_stream(s.subject, topic)
        else:
            yield {"event": "status", "phase": "searching"}
            query = decision.get("standalone_query") or clean
            meta, deltas = self.rag.generate_reply_stream(
                s.subject, query, history=history, plan=decision)
        acc = []
        for d in deltas:                 # may raise RateLimitError / URLError -> route maps
            acc.append(d)
            yield {"event": "token", "delta": d}
        full = "".join(acc)
        if meta.get("grounding_status") == "grounded":
            full = self.rag.ensure_source_references(
                full, len(meta.get("evidence", {}).get("sources") or []))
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
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=full,
            grounding_status=meta.get("grounding_status"),
            answer_meta=meta.get("answer_meta"),
            evidence=meta.get("evidence"),
            next_actions=meta.get("next_actions"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=suggestion_status)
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
        result["answer_meta"] = {
            "question_type": decision.get("question_type") or "conceptual",
            "depth": decision.get("answer_depth") or "standard",
            "grounding_status": status,
        }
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
        if status in {"off_subject", "unrelated", "roadmap", "insufficient"}:
            actions = []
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
    @staticmethod
    def _msg_out(m: TutorMessage) -> ChatMessage:
        return TutorRepository.to_chat_message(m)

    @staticmethod
    def session_out(s: TutorSession) -> ChatSession:
        return ChatSession(id=s.id, subject=s.subject, title=s.title,
                           created_at=s.created_at.isoformat() if s.created_at else None)
