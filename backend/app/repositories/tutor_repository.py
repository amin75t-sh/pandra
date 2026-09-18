#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for Tutor sessions and messages. Pure persistence, no domain
logic — constructed per-request with a Session, mirroring the other repos."""
from typing import Optional, List, NamedTuple
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from backend.app.models.tutor import TutorSession, TutorMessage, _now


class SessionRow(NamedTuple):
    """One history-list entry: the conversation plus its derived summary.

    Derived rather than denormalized — a stored counter would be one more
    invariant to keep true across three message-writing paths, and this list is
    read at human speed on a per-user scale.
    """
    session: TutorSession
    message_count: int
    last_text: str


class TutorRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- sessions -----------------------------------------------------------
    def get_session(self, session_id: str) -> Optional[TutorSession]:
        return self.db.get(TutorSession, session_id)

    def create_session(self, *, user_id: str, subject: str,
                       subject_en: Optional[str] = None,
                       title: Optional[str] = None) -> TutorSession:
        s = TutorSession(user_id=user_id, subject=subject,
                         subject_en=subject_en, title=title)
        self.db.add(s)
        self.db.commit()
        self.db.refresh(s)
        return s

    def list_sessions(self, user_id: str, *, subject: Optional[str] = None,
                      q: Optional[str] = None, limit: int = 50,
                      offset: int = 0) -> List[SessionRow]:
        """The user's conversations, newest-used first, with a summary each.

        `subject` filters to one subject; `q` matches the title OR any message
        text (case-insensitive, substring). The text match is an IN-subquery,
        not a join: a join returns the chat once per matching message.
        """
        counts = (select(TutorMessage.session_id.label("sid"),
                         func.count(TutorMessage.id).label("n"))
                  .group_by(TutorMessage.session_id).subquery())
        stmt = (select(TutorSession, func.coalesce(counts.c.n, 0))
                .outerjoin(counts, counts.c.sid == TutorSession.id)
                .where(TutorSession.user_id == user_id))
        if subject:
            stmt = stmt.where(TutorSession.subject == subject)
        if q and q.strip():
            like = f"%{q.strip()}%"
            matching = (select(TutorMessage.session_id)
                        .where(TutorMessage.text.ilike(like)))
            stmt = stmt.where(or_(TutorSession.title.ilike(like),
                                  TutorSession.id.in_(matching)))
        stmt = (stmt.order_by(TutorSession.updated_at.desc())
                .limit(limit).offset(offset))
        rows = self.db.execute(stmt).all()
        previews = self._last_texts([s.id for s, _ in rows])
        return [SessionRow(session=s, message_count=int(n),
                           last_text=previews.get(s.id, ""))
                for s, n in rows]

    def _last_texts(self, session_ids: List[str]) -> dict:
        """{session_id: newest message text} for the given sessions, in one
        query. A window function keeps this from becoming N+1."""
        if not session_ids:
            return {}
        ranked = (select(
            TutorMessage.session_id.label("sid"),
            TutorMessage.text.label("text"),
            func.row_number().over(
                partition_by=TutorMessage.session_id,
                order_by=TutorMessage.created_at.desc()).label("rn"))
            .where(TutorMessage.session_id.in_(session_ids)).subquery())
        rows = self.db.execute(
            select(ranked.c.sid, ranked.c.text).where(ranked.c.rn == 1)).all()
        return {sid: text for sid, text in rows}

    def latest_empty_session(self, user_id: str,
                            subject: str) -> Optional[TutorSession]:
        """The user's newest conversation in this subject that has no *user*
        message yet, or None.

        "No user message" rather than "no messages at all" on purpose: it stays
        correct if a system/opener turn is ever persisted. Callers use it so a
        student tapping «گفتگوی جدید» three times doesn't pile up three empty
        chats in their history.
        """
        no_user_msg = ~exists().where(
            TutorMessage.session_id == TutorSession.id,
            TutorMessage.author == "user")
        stmt = (select(TutorSession)
                .where(TutorSession.user_id == user_id,
                       TutorSession.subject == subject,
                       no_user_msg)
                .order_by(TutorSession.created_at.desc()))
        return self.db.scalars(stmt).first()

    def delete_session(self, session: TutorSession) -> None:
        """Delete a conversation and its messages.

        Must go through the ORM: `tutor_messages.session_id` declares
        ON DELETE CASCADE, but this app never sets `PRAGMA foreign_keys=ON`
        (see the note in roadmap_repository.py), so the FK cascade never fires.
        The relationship's `cascade="all, delete-orphan"` does — via db.delete().
        """
        self.db.delete(session)
        self.db.commit()

    def set_title(self, session_id: str, title: str) -> None:
        s = self.db.get(TutorSession, session_id)
        if s is None:
            return
        s.title = title
        self.db.commit()

    # ---- messages -----------------------------------------------------------
    def list_messages(self, session_id: str) -> List[TutorMessage]:
        stmt = (select(TutorMessage)
                .where(TutorMessage.session_id == session_id)
                .order_by(TutorMessage.created_at))
        return list(self.db.scalars(stmt).all())

    def add_message(self, *, session_id: str, author: str, text: str,
                    grounding_status: Optional[str] = None,
                    answer_meta: Optional[dict] = None,
                    evidence: Optional[dict] = None,
                    next_actions: Optional[list] = None,
                    roadmap_suggestion: Optional[dict] = None,
                    roadmap_suggestion_status: Optional[str] = None,
                    quiz: Optional[dict] = None,
                    quiz_status: Optional[str] = None,
                    image_reading: Optional[dict] = None,
                    image_reading_status: Optional[str] = None) -> TutorMessage:
        m = TutorMessage(
            session_id=session_id, author=author, text=text,
            grounding_status=grounding_status,
            answer_meta=answer_meta,
            evidence=evidence,
            next_actions=next_actions,
            roadmap_suggestion=roadmap_suggestion,
            roadmap_suggestion_status=roadmap_suggestion_status,
            quiz=quiz, quiz_status=quiz_status,
            image_reading=image_reading,
            image_reading_status=image_reading_status)
        self.db.add(m)
        # Touch the parent so history sorts by last use. `onupdate` fires only
        # on an UPDATE of the session row, which inserting a message is not.
        parent = self.db.get(TutorSession, session_id)
        if parent is not None:
            parent.updated_at = _now()
        self.db.commit()
        self.db.refresh(m)
        return m

    def get_message(self, message_id: str) -> Optional[TutorMessage]:
        return self.db.get(TutorMessage, message_id)

    def set_quiz_status(self, message_id: str, status: str) -> None:
        """Advance a quiz message's state (asked -> answered). Kept here so the
        service never touches the session directly."""
        m = self.db.get(TutorMessage, message_id)
        if m is None:
            return
        m.quiz_status = status
        self.db.commit()

    def set_roadmap_suggestion_status(
        self, message_id: str, status: str,
        linked_roadmap_id: Optional[str] = None,
    ) -> Optional[TutorMessage]:
        """Atomic status update. If linked_roadmap_id is provided it is written
        too (used when status transitions to 'created')."""
        m = self.db.get(TutorMessage, message_id)
        if m is None:
            return None
        m.roadmap_suggestion_status = status
        if linked_roadmap_id is not None:
            m.linked_roadmap_id = linked_roadmap_id
        self.db.commit()
        self.db.refresh(m)
        return m

    def to_chat_message(self, m: TutorMessage):
        """Map a TutorMessage row to a ChatMessage schema, rehydrating the
        roadmap suggestion (if any) from its stored JSON + status + link."""
        # local import to avoid a circular import at module load time
        from backend.app.schemas.tutor import (
            AnswerMeta, ChatMessage, Evidence, ImageReading, NextAction,
            QuizQuestion, RoadmapSuggestion)
        suggested = None
        if m.roadmap_suggestion and m.roadmap_suggestion_status:
            suggested = RoadmapSuggestion(
                title=m.roadmap_suggestion.get("title", ""),
                subject=m.roadmap_suggestion.get("subject", ""),
                closing_line=m.roadmap_suggestion.get("closing_line", ""),
                reason_code=m.roadmap_suggestion.get("reason_code", ""),
                reason=m.roadmap_suggestion.get("reason", ""),
                status=m.roadmap_suggestion_status,
                roadmap_id=m.linked_roadmap_id,
            )
        answer_meta = AnswerMeta(**m.answer_meta) if m.answer_meta else None
        evidence = Evidence(**(m.evidence or {"sources": []}))
        next_actions = [NextAction(**item) for item in (m.next_actions or [])]
        quiz = None
        if m.quiz:
            # tolerate rows written by an older shape: the client only needs the
            # fields it renders, and a malformed quiz must never 500 the thread
            quiz = QuizQuestion(**{k: v for k, v in m.quiz.items()
                                   if k in QuizQuestion.model_fields})
            quiz.status = m.quiz_status or quiz.status
        from backend.app.services import attachment_store
        reading = None
        if m.image_reading and m.image_reading_status:
            reading = ImageReading(**m.image_reading, status=m.image_reading_status)
        attachment = self.attachment_for_message(m.id)
        attachment_url = (attachment_store.signed_path(attachment.id)
                          if attachment else None)
        return ChatMessage(author=m.author, text=m.text,
                           id=m.id, session_id=m.session_id,
                           answer_meta=answer_meta,
                           evidence=evidence,
                           next_actions=next_actions,
                           suggested_roadmap=suggested,
                           quiz=quiz,
                           attachment_url=attachment_url,
                           image_reading=reading)

    # ---- attachments --------------------------------------------------------
    def add_attachment(self, *, user_id: str, meta: dict) -> "TutorAttachment":
        from backend.app.models.tutor_attachment import TutorAttachment
        a = TutorAttachment(id=meta["id"], user_id=user_id, mime=meta["mime"],
                            bytes=meta["bytes"], width=meta["width"],
                            height=meta["height"], sha256=meta["sha256"])
        self.db.add(a)
        self.db.commit()
        self.db.refresh(a)
        return a

    def get_attachment(self, attachment_id: str):
        from backend.app.models.tutor_attachment import TutorAttachment
        return self.db.get(TutorAttachment, attachment_id)

    def link_attachment(self, attachment_id: str, message_id: str) -> None:
        a = self.get_attachment(attachment_id)
        if a is not None:
            a.message_id = message_id
            self.db.commit()

    def attachment_for_message(self, message_id: str):
        from backend.app.models.tutor_attachment import TutorAttachment
        return (self.db.query(TutorAttachment)
                .filter(TutorAttachment.message_id == message_id).first())

    def sweep_expired_attachments(self, older_than_days: int = 30) -> List[str]:
        """Ids of attachments past their retention window. The ROW is deleted so
        `attachment_url` serialises as null, but the message, its reading and its
        answer are untouched — the conversation stays readable, only the photo
        goes."""
        from datetime import timedelta
        from backend.app.models.tutor_attachment import TutorAttachment
        cutoff = _now() - timedelta(days=older_than_days)
        rows = (self.db.query(TutorAttachment)
                .filter(TutorAttachment.created_at < cutoff).all())
        ids = [r.id for r in rows]
        for r in rows:
            self.db.delete(r)
        self.db.commit()
        return ids

    def sweep_orphan_attachments(self, older_than_hours: int = 24) -> List[str]:
        """Ids of uploads that were never attached to a message. The caller
        deletes the files; this only clears the rows."""
        from datetime import timedelta
        from backend.app.models.tutor_attachment import TutorAttachment
        cutoff = _now() - timedelta(hours=older_than_hours)
        rows = (self.db.query(TutorAttachment)
                .filter(TutorAttachment.message_id.is_(None),
                        TutorAttachment.created_at < cutoff).all())
        ids = [r.id for r in rows]
        for r in rows:
            self.db.delete(r)
        self.db.commit()
        return ids
