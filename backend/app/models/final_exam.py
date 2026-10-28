#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for the final exam bank
(docs/superpowers/specs/2026-10-06-final-exam-bank-design.md).

An exam is one official paper; its questions carry the official answer, a
reviewed explanation and textbook refs. An attempt is a learner's snapshot of a
question list — whatever it was started with stays readable even if the exam is
later archived or made paid (see FinalExamService).
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base

EXAM_STATUSES = ("draft", "published", "archived")
REVIEW_STATUSES = ("draft", "approved")
TRACKS = ("riazi", "tajrobi", "ensani", "common")
ATTEMPT_MODES = ("exam", "chapter")
# The learner's three-way self-grade of one answer; the score follows from it
# (full = the بارم, half = half of it, zero = 0). See FinalExamService.set_grades.
SELF_GRADES = ("full", "half", "zero")
REPORT_REASONS = ("text", "answer", "score", "figure", "other")


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class FinalExam(Base):
    __tablename__ = "final_exams"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Same key as ai/config/subjects.py `subject_en` (chemistry, physics, …) so
    # ingest can find the textbook; subjects with no book still ingest, unreffed.
    subject: Mapped[str] = mapped_column(String(40), index=True)
    title_fa: Mapped[str] = mapped_column(String(80))
    grade: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    # One paper can serve several tracks (شیمی ۳ is the same for riazi and tajrobi).
    tracks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    session_label: Mapped[str] = mapped_column(String(40))
    year: Mapped[int] = mapped_column(Integer)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    total_score: Mapped[float] = mapped_column(Float, default=20.0, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False, index=True)
    is_free: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_questions_pdf: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    source_key_pdf: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    ingest_warnings: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # Question ids drawn for the light-review spot check (see final_exam_publish).
    # Nullable so _sync_missing_columns can add it; None reads as "not drawn".
    review_sample: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    questions: Mapped[list["FinalExamQuestion"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan",
        order_by="FinalExamQuestion.position")


class FinalExamQuestion(Base):
    __tablename__ = "final_exam_questions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    exam_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("final_exams.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(20))
    body_md: Mapped[str] = mapped_column(Text)
    figures: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    max_score: Mapped[float] = mapped_column(Float)
    official_answer_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    explanation_md: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # [{"book": "شیمی ۳", "grade": 12, "chapter": 2, "page": 40}, ...]
    textbook_refs: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    chapter: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    review_status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False)
    # Set when learner reports reach FINAL_EXAM_REPORT_HIDE_THRESHOLD; cleared by
    # staff ("رفع گزارش‌ها"). Nullable so _sync_missing_columns can add it.
    hidden_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    exam: Mapped[FinalExam] = relationship(back_populates="questions")


class FinalExamAttempt(Base):
    __tablename__ = "final_exam_attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(10))
    # No cascade on purpose: a published exam is archived, never deleted.
    exam_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("final_exams.id"), nullable=True, index=True)
    subject: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    chapter: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    question_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    revealed: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    self_scores: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    total_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    graded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Every column below is nullable so _sync_missing_columns can add it to the
    # prod table; None reads as empty / never.
    # Question ids the learner marked «علامت برای بعد» while sitting the exam.
    flags: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=list)
    # {question_id: "full" | "half" | "zero"}; self_scores stays the score of record.
    self_grades: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, default=dict)
    # Mistakes the learner went over with the tutor and marked «فهمیدم».
    reviewed: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=list)
    # The exam clock stops while paused: paused_at is when the current pause
    # began, paused_seconds the total of the pauses already over.
    paused_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    paused_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=0)


class FinalExamFreePick(Base):
    """The one exam per subject a non-subscriber chose to open for free
    (spec «تصمیم‌های محصول»). Permanent: a pick is never changed or released."""
    __tablename__ = "final_exam_free_picks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(40))
    # No cascade: a published exam is archived, never deleted.
    exam_id: Mapped[str] = mapped_column(String(36), ForeignKey("final_exams.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "subject", name="uq_final_exam_free_pick_user_subject"),
    )


class FinalExamQuestionReport(Base):
    """A learner's «گزارش اشتباه» on one question. One per (question, user)."""
    __tablename__ = "final_exam_question_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("final_exam_questions.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("question_id", "user_id", name="uq_final_exam_report_question_user"),
    )
