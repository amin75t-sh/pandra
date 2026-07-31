#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for the Level & XP system (spec §8).

Postgres-shaped in the spec (UUID/JSONB/TIMESTAMPTZ); adapted here to the project's
conventions: String(36) ids, JSON, DateTime — the same shape the auth/roadmap
models use, so it runs on SQLite (dev) and PostgreSQL (prod) unchanged.
"""
import uuid
from datetime import datetime, timezone, date
from typing import Optional
from sqlalchemy import (
    String, Integer, Boolean, DateTime, Date, JSON, ForeignKey,
    UniqueConstraint, Index)
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UserProgress(Base):
    """One row per learner: the authoritative cumulative XP, derived level, and
    streak state. `total_xp` never decreases; `current_level` is derived from it."""
    __tablename__ = "user_progress"
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    total_xp: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    current_streak_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    longest_streak_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_qualifying_activity_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class XpEvent(Base):
    """Append-only ledger of every XP award (spec §8). The unique
    (user_id, idempotency_key) is what makes awards idempotent: a replayed action
    can never add XP twice."""
    __tablename__ = "xp_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_xp: Mapped[int] = mapped_column(Integer, nullable=False)
    awarded_xp: Mapped[int] = mapped_column(Integer, nullable=False)
    source_entity_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_entity_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    lesson_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    attempt_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    # `metadata` is reserved on the declarative base, so the attribute is
    # `event_metadata` while the column keeps the spec's name.
    event_metadata: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    cap_applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_xp_events_user_idem"),
        Index("xp_events_user_created_idx", "user_id", "created_at"),
    )


class QuizAnswerAttempt(Base):
    """One row per submitted quiz answer, evaluated SERVER-side against the stored
    correct_index. Gives `mistake_corrected` a real attempt sequence: a prior
    incorrect row for the same (user, node, question) means a later correct answer
    is a correction, not a first-try win."""
    __tablename__ = "quiz_answer_attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    roadmap_node_id: Mapped[str] = mapped_column(String(36), index=True)
    question_index: Mapped[int] = mapped_column(Integer, nullable=False)
    selected_index: Mapped[int] = mapped_column(Integer, nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        Index("quiz_attempt_lookup_idx", "user_id", "roadmap_node_id", "question_index"),
    )


class UserBadge(Base):
    """Optional badge grants (spec §8). Off by default via XP_ENABLE_BADGES."""
    __tablename__ = "user_badges"
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    badge_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    earned_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
