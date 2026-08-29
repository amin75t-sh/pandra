#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models backing the profile surfaces: settings, focus sessions and
quiz results.

These are the three things the app previously faked in the frontend's
`mockData.ts`. They follow the same conventions as the auth/progress models —
String(36) ids, JSON columns, naive-UTC DateTime — so they run unchanged on
SQLite (dev) and PostgreSQL (prod).
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    String, Integer, Boolean, DateTime, Text, JSON, ForeignKey, Index)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UserSettings(Base):
    """One row per learner. Created lazily on first read so a fresh account still
    has a complete, defaulted settings payload without a signup-time write."""
    __tablename__ = "user_settings"
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    daily_goal_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    smart_reminders: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="fa")
    # Opt-in analytics/telemetry — the "حریم خصوصی" row in the settings list.
    share_progress: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Cosmetic only — nullable because the no-Alembic self-heal only ever adds
    # nullable columns to a live table; defaulted to "pansa-default" in the
    # service layer, not here.
    avatar_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


# A focus session is only ever in one of these states. `running` and `paused` are
# live; `completed` and `abandoned` are terminal and never transition again.
FOCUS_STATUSES = ("running", "paused", "completed", "abandoned")
FOCUS_TERMINAL_STATUSES = ("completed", "abandoned")


class FocusSession(Base):
    """A single pomodoro-style focus run.

    `elapsed_seconds` is client-reported but bounded by `planned_seconds` on
    write, so a tampered client cannot inflate the "ساعت تمرکز" stat arbitrarily.
    """
    __tablename__ = "focus_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    topic: Mapped[str] = mapped_column(String(160))
    goal: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    planned_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    elapsed_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        Index("focus_sessions_user_started_idx", "user_id", "started_at"),
    )


class QuizResult(Base):
    """The summary of one finished quiz run — what the Result screen shows.

    Per-answer rows already live in `quiz_answer_attempts` (they drive XP and the
    mistake-corrected bonus); this is the roll-up the learner sees afterwards and
    the source of the "دقت آزمون" profile stat.
    """
    __tablename__ = "quiz_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    roadmap_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    node_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    subject: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    total_questions: Mapped[int] = mapped_column(Integer, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # 0–100, computed server-side from correct/total — never trusted from the client.
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    strengths: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    weaknesses: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    recommendation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    __table_args__ = (
        Index("quiz_results_user_created_idx", "user_id", "created_at"),
    )
