#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for Tutor sessions and messages. Pure persistence, no domain
logic — constructed per-request with a Session, mirroring the other repos."""
from typing import Optional, List, NamedTuple
from sqlalchemy import exists, func, or_, select, update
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
                       title: Optional[str] = None,
                       final_exam_attempt_id: Optional[str] = None,
                       final_exam_question_id: Optional[str] = None,
                       primary_scope: Optional[dict] = None) -> TutorSession:
        s = TutorSession(user_id=user_id, subject=subject,
                         subject_en=subject_en, title=title,
                         final_exam_attempt_id=final_exam_attempt_id,
                         final_exam_question_id=final_exam_question_id,
                         primary_scope=primary_scope)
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

    def final_exam_session(self, user_id: str, attempt_id: str,
                           question_id: str) -> Optional[TutorSession]:
        """The chat already opened for this question of this attempt, if any."""
        stmt = (select(TutorSession)
                .where(TutorSession.user_id == user_id,
                       TutorSession.final_exam_attempt_id == attempt_id,
                       TutorSession.final_exam_question_id == question_id)
                .order_by(TutorSession.created_at.desc()))
        return self.db.scalars(stmt).first()

    def latest_empty_session(self, user_id: str, subject: str,
                            *, primary_scope: Optional[dict] = None) -> Optional[TutorSession]:
        """The user's newest conversation in this subject that has no *user*
        message yet, or None.

        "No user message" rather than "no messages at all" on purpose: it stays
        correct if a system/opener turn is ever persisted. Callers use it so a
        student tapping «گفتگوی جدید» three times doesn't pile up three empty
        chats in their history. A chat bound to a final-exam question is never
        reused for a plain «گفتگوی جدید»: it would carry that question along.
        """
        no_user_msg = ~exists().where(
            TutorMessage.session_id == TutorSession.id,
            TutorMessage.author == "user")
        stmt = (select(TutorSession)
                .where(TutorSession.user_id == user_id,
                       TutorSession.subject == subject,
                       TutorSession.final_exam_question_id.is_(None),
                       no_user_msg)
                .order_by(TutorSession.created_at.desc()))
        # Scope match is checked in Python so SQLite/PostgreSQL JSON equality
        # quirks cannot mix V1 (NULL scope) with a Primary V2 conversation.
        for session in self.db.scalars(stmt).all():
            if primary_scope is None:
                if session.primary_scope is None:
                    return session
            elif session.primary_scope == primary_scope:
                return session
        return None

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
    def list_messages(self, session_id: str, *,
                      subject_revision: Optional[int] = None) -> List[TutorMessage]:
        stmt = select(TutorMessage).where(TutorMessage.session_id == session_id)
        if subject_revision is not None:
            stmt = stmt.where(
                func.coalesce(TutorMessage.subject_revision, 0) == int(subject_revision)
            )
        stmt = stmt.order_by(TutorMessage.created_at)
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
                    image_reading_status: Optional[str] = None,
                    teaching: Optional[dict] = None,
                    subject_at_send: Optional[str] = None,
                    subject_revision: Optional[int] = None,
                    commit: bool = True) -> TutorMessage:
        parent = self.db.get(TutorSession, session_id)
        if subject_at_send is None and parent is not None:
            subject_at_send = parent.subject
        if subject_revision is None and parent is not None:
            subject_revision = int(getattr(parent, "subject_revision", 0) or 0)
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
            image_reading_status=image_reading_status,
            teaching=teaching,
            subject_at_send=subject_at_send,
            subject_revision=subject_revision)
        self.db.add(m)
        # Touch the parent so history sorts by last use. `onupdate` fires only
        # on an UPDATE of the session row, which inserting a message is not.
        if parent is not None:
            parent.updated_at = _now()
        if commit:
            self.db.commit()
            self.db.refresh(m)
        else:
            self.db.flush()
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

    def set_image_reading(self, message_id: str, reading: Optional[dict],
                          status: str) -> None:
        """Advance an image reading's state (pending -> confirmed | corrected |
        skipped). `reading` replaces the stored JSON when given (a correction
        re-derives the whole thing); `None` leaves it as-is so a plain
        confirm/skip only flips the status column."""
        m = self.db.get(TutorMessage, message_id)
        if m is None:
            return
        if reading is not None:
            m.image_reading = reading
        m.image_reading_status = status
        self.db.commit()

    def transition_roadmap_suggestion(self, message_id: str, from_statuses,
                                      status: str) -> bool:
        """Move the suggestion to `status` only if it is still in one of
        `from_statuses`: one conditional UPDATE, so of two concurrent accepts
        exactly one wins. False when it had already moved on."""
        result = self.db.execute(
            update(TutorMessage)
            .where(TutorMessage.id == message_id,
                   TutorMessage.roadmap_suggestion_status.in_(tuple(from_statuses)))
            .values(roadmap_suggestion_status=status)
            .execution_options(synchronize_session=False))
        self.db.commit()
        return result.rowcount == 1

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
        """Map a single TutorMessage row to a ChatMessage schema. Looks its
        attachment/voice up with its own query — fine for the handful of rows a
        single request writes/returns (post_message, quiz grading, an image
        turn), but see `to_chat_messages` for a whole conversation's worth."""
        return self._build_chat_message(
            m, self.attachment_for_message(m.id), self.voice_for_message(m.id))

    def to_chat_messages(self, messages: List[TutorMessage]) -> List:
        """Batch form of `to_chat_message` for a full message list: ONE query
        for every linked attachment/voice instead of one per row. `_last_texts`
        above batches session previews the same way, for the same reason —
        GET /messages on a long conversation must not issue N extra SELECTs."""
        ids = [m.id for m in messages]
        attachments = self.attachments_for_messages(ids)
        voices = self.voices_for_messages(ids)
        return [self._build_chat_message(m, attachments.get(m.id), voices.get(m.id))
                for m in messages]

    def _build_chat_message(self, m: TutorMessage, attachment, voice=None):
        """Shared construction for to_chat_message/to_chat_messages: `attachment`
        and `voice` are the already-resolved rows (or None), never queried
        here, so this method itself never causes an N+1."""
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
        reading = None
        if m.image_reading and m.image_reading_status:
            # same tolerance as quiz above: `status` is stored in its own
            # column, never inside the JSON blob, but if a future write path
            # (e.g. the correction flow) ever round-trips a dumped ImageReading
            # back in, a stray "status" key must not 500 the whole thread with
            # "got multiple values for keyword argument 'status'".
            reading = ImageReading(
                **{k: v for k, v in m.image_reading.items() if k != "status"},
                status=m.image_reading_status)
        from backend.app.services import attachment_store, voice_store
        attachment_url = (attachment_store.signed_path(attachment.id)
                          if attachment else None)
        voice_url = (voice_store.signed_path(voice.id) if voice else None)
        from backend.app.services.teaching import decode_teaching
        return ChatMessage(author=m.author, text=m.text,
                           id=m.id, session_id=m.session_id,
                           subject_at_send=getattr(m, "subject_at_send", None),
                           subject_revision=getattr(m, "subject_revision", None),
                           answer_meta=answer_meta,
                           evidence=evidence,
                           next_actions=next_actions,
                           suggested_roadmap=suggested,
                           quiz=quiz,
                           attachment_url=attachment_url,
                           image_reading=reading,
                           teaching=decode_teaching(getattr(m, "teaching", None)),
                           voice_url=voice_url,
                           voice_duration_ms=voice.duration_ms if voice else None,
                           voice_waveform=voice.waveform if voice else None)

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

    def link_attachment(self, attachment_id: str, message_id: str, *,
                        commit: bool = True) -> None:
        a = self.get_attachment(attachment_id)
        if a is not None:
            a.message_id = message_id
            if commit:
                self.db.commit()
            else:
                self.db.flush()

    def claim_attachment(self, attachment_id: str, user_id: str, message_id: str, *,
                         commit: bool = False) -> bool:
        """Atomically link an unconsumed attachment owned by `user_id`."""
        from backend.app.models.tutor_attachment import TutorAttachment
        result = self.db.execute(
            update(TutorAttachment)
            .where(TutorAttachment.id == attachment_id,
                   TutorAttachment.user_id == user_id,
                   TutorAttachment.message_id.is_(None))
            .values(message_id=message_id)
            .execution_options(synchronize_session=False))
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return result.rowcount == 1

    def attachment_for_message(self, message_id: str):
        from backend.app.models.tutor_attachment import TutorAttachment
        return (self.db.query(TutorAttachment)
                .filter(TutorAttachment.message_id == message_id).first())

    def attachments_for_messages(self, message_ids: List[str]) -> dict:
        """{message_id: TutorAttachment} for every id in ONE query — the batched
        form of `attachment_for_message`, the same shape as `_last_texts` above.
        Used by `to_chat_messages` so listing a conversation costs one query for
        every linked image, not one per message."""
        from backend.app.models.tutor_attachment import TutorAttachment
        if not message_ids:
            return {}
        rows = (self.db.query(TutorAttachment)
                .filter(TutorAttachment.message_id.in_(message_ids)).all())
        return {r.message_id: r for r in rows}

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

    # ---- voices -------------------------------------------------------------
    def add_voice(self, *, user_id: str, meta: dict):
        from backend.app.models.tutor_voice import TutorVoice
        v = TutorVoice(
            id=meta["id"], user_id=user_id, mime=meta["mime"], ext=meta["ext"],
            bytes=meta["bytes"], duration_ms=meta["duration_ms"],
            waveform=meta.get("waveform") or [], sha256=meta["sha256"])
        self.db.add(v)
        self.db.commit()
        self.db.refresh(v)
        return v

    def get_voice(self, voice_id: str):
        from backend.app.models.tutor_voice import TutorVoice
        return self.db.get(TutorVoice, voice_id)

    def link_voice(self, voice_id: str, message_id: str, *,
                   commit: bool = True) -> None:
        v = self.get_voice(voice_id)
        if v is not None:
            v.message_id = message_id
            if commit:
                self.db.commit()
            else:
                self.db.flush()

    def claim_voice(self, voice_id: str, user_id: str, message_id: str, *,
                    commit: bool = False) -> bool:
        """Atomically link an unconsumed voice clip owned by `user_id`."""
        from backend.app.models.tutor_voice import TutorVoice
        result = self.db.execute(
            update(TutorVoice)
            .where(TutorVoice.id == voice_id,
                   TutorVoice.user_id == user_id,
                   TutorVoice.message_id.is_(None))
            .values(message_id=message_id)
            .execution_options(synchronize_session=False))
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return result.rowcount == 1

    def voice_for_message(self, message_id: str):
        from backend.app.models.tutor_voice import TutorVoice
        return (self.db.query(TutorVoice)
                .filter(TutorVoice.message_id == message_id).first())

    def voices_for_messages(self, message_ids: List[str]) -> dict:
        from backend.app.models.tutor_voice import TutorVoice
        if not message_ids:
            return {}
        rows = (self.db.query(TutorVoice)
                .filter(TutorVoice.message_id.in_(message_ids)).all())
        return {r.message_id: r for r in rows}

    def sweep_expired_voices(self, older_than_days: int = 30) -> List[tuple]:
        from datetime import timedelta
        from backend.app.models.tutor_voice import TutorVoice
        cutoff = _now() - timedelta(days=older_than_days)
        rows = (self.db.query(TutorVoice)
                .filter(TutorVoice.created_at < cutoff).all())
        removed = [(r.id, r.ext) for r in rows]
        for r in rows:
            self.db.delete(r)
        self.db.commit()
        return removed

    def sweep_orphan_voices(self, older_than_hours: int = 24) -> List[tuple]:
        from datetime import timedelta
        from backend.app.models.tutor_voice import TutorVoice
        cutoff = _now() - timedelta(hours=older_than_hours)
        rows = (self.db.query(TutorVoice)
                .filter(TutorVoice.message_id.is_(None),
                        TutorVoice.created_at < cutoff).all())
        removed = [(r.id, r.ext) for r in rows]
        for r in rows:
            self.db.delete(r)
        self.db.commit()
        return removed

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
