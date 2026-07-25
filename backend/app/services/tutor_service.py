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
from backend.app.schemas.tutor import SubjectInfo, ChatSession, ChatMessage, RoadmapSuggestion
from backend.app.services.tutor_rag_service import TutorRagService

import ai.config as CFG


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

    def post_message(self, user: User, session_id: str,
                     text: str) -> Tuple[ChatMessage, ChatMessage]:
        """Generate the grounded reply FIRST, then persist both messages
        atomically. On a provider failure nothing is stored, which keeps the
        frontend's optimistic-bubble rollback correct."""
        s = self._owned_session(user, session_id)
        # may raise RateLimitError / URLError -> mapped by the route; persists nothing
        result = self.rag.generate_reply(s.subject, text.strip())
        suggestion = None
        if result.get("roadmap_worthy") and result.get("roadmap_title"):
            suggestion = {
                "title": result["roadmap_title"],
                "subject": s.subject,
                "closing_line": result.get("roadmap_closing_line", ""),
            }
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=text.strip())
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=result["text"],
            grounding_status=result.get("grounding_status"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=("pending" if suggestion else None))
        return self._msg_out(user_row), self._msg_out(ai_row)

    def post_message_stream(self, user: User, session_id: str, text: str):
        """Generator of semantic events (status/token/done). Streams the answer,
        then persists BOTH messages atomically once the stream completes —
        nothing is persisted if the provider fails mid-stream (the delta loop
        raises before the add_message calls run)."""
        s = self._owned_session(user, session_id)
        clean = text.strip()
        yield {"event": "status", "phase": "searching"}
        meta, deltas = self.rag.generate_reply_stream(s.subject, clean)
        acc = []
        for d in deltas:                 # may raise RateLimitError / URLError -> route maps
            acc.append(d)
            yield {"event": "token", "delta": d}
        full = "".join(acc)
        suggestion = None
        if meta.get("roadmap_worthy") and meta.get("roadmap_title"):
            suggestion = {
                "title": meta["roadmap_title"],
                "subject": s.subject,
                "closing_line": meta.get("roadmap_closing_line", ""),
            }
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=clean)
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=full,
            grounding_status=meta.get("grounding_status"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=("pending" if suggestion else None))
        yield {"event": "done",
               "user": self._msg_out(user_row).model_dump(),
               "ai": self._msg_out(ai_row).model_dump()}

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
