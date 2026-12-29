#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for the subject-scoped AI Tutor (sessions + messages).

A TutorSession is one conversation owned by a user, tagged with a subject.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Integer, JSON, String, Text, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TutorSession(Base):
    """One conversation owned by a user, locked to a single subject.

    A user may hold many conversations per subject — the history list is flat
    and the subject is a property of each chat, not a key for it.
    """
    __tablename__ = "tutor_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(80))       # Persian label, e.g. "شیمی"
    subject_en: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    title: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    # Set on a chat opened from one final-exam question («مرور اشتباه‌ها»): the
    # tutor then knows that question, its official answer and the learner's
    # self-grade (FinalExamService.chat_context). Plain strings, no FK: deleting
    # an attempt must not take the chat with it.
    final_exam_attempt_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    final_exam_question_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # Fixed Primary V2 identity for this conversation: JSON
    # {grade, book_id, subject_id, release_id}. NULL belongs to V1 only and
    # must never be mixed with a primary conversation.
    primary_scope: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    subject_revision: Mapped[Optional[int]] = mapped_column(Integer, default=0, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    messages: Mapped[list["TutorMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan",
        order_by="TutorMessage.created_at")


class TutorMessage(Base):
    __tablename__ = "tutor_messages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("tutor_sessions.id", ondelete="CASCADE"), index=True)
    author: Mapped[str] = mapped_column(String(8))          # "user" | "ai"
    text: Mapped[str] = mapped_column(Text)
    # provenance for AI replies: "grounded" | "insufficient" (user msgs: None)
    grounding_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # Structured AI response contract. Nullable keeps every pre-existing row
    # readable; serializers expose safe empty defaults to clients.
    answer_meta: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    evidence: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    next_actions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    # roadmap suggestion state — null on user messages and on AI messages that
    # weren't roadmap-worthy. See RoadmapSuggestionService for the state machine.
    roadmap_suggestion: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    roadmap_suggestion_status: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    linked_roadmap_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # quick_check state — the same shape as the roadmap_suggestion pair above.
    # `quiz` holds the generated question (options, correct_index, explanation);
    # `quiz_status` is asked -> answered. When the newest AI message in a session
    # is still "asked", the student's next message is graded as an answer instead
    # of being classified as a fresh question. Null on every other message.
    quiz: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    quiz_status: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    # image reading state — the same shape as the quiz pair above.
    # `image_reading` holds the validated reading from ai/rag/vision.py;
    # `image_reading_status` runs pending -> confirmed | corrected | skipped.
    # While the newest AI message is "pending", the student's next message is
    # read as a CORRECTION of the reading rather than as a fresh question.
    image_reading: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    image_reading_status: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    # Structured TeachingV1 response payload (optional; unknown versions degrade to None).
    teaching: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    subject_at_send: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    subject_revision: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    session: Mapped["TutorSession"] = relationship(back_populates="messages")
    # This app never sets `PRAGMA foreign_keys=ON` (see TutorRepository.
    # delete_session), so the FK's `ondelete="CASCADE"` never actually fires at
    # the DB level. This relationship's `cascade="all, delete-orphan"` is what
    # deletes attachments in practice, the same way TutorSession.messages
    # cascades message deletes when a session is deleted via the ORM.
    attachments: Mapped[list["TutorAttachment"]] = relationship(
        back_populates="message", cascade="all, delete-orphan")
    voices: Mapped[list["TutorVoice"]] = relationship(
        back_populates="message", cascade="all, delete-orphan")


# Ensure TutorVoice is registered before mapper configuration runs on import.
import backend.app.models.tutor_voice  # noqa: F401, E402
