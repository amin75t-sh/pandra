#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy model for the Daily Challenge feature
(docs/superpowers/specs/2026-09-17-daily-challenge-design.md).

One row per (user, local calendar day). `items` is fixed at 3 entries, assembled
once at generation time; `answers` fills in as the learner submits each one. Kept
in its own module so the XP/Level system (backend/app/models/progress.py) never
has to change to support it.
"""
import uuid
from datetime import datetime, timezone, date
from typing import Optional
from sqlalchemy import String, Date, DateTime, JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DailyChallenge(Base):
    __tablename__ = "daily_challenges"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    challenge_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Each entry: {"roadmapId", "nodeId", "questionIndex", "source": "recent"|"weak_topic"}.
    # Never contains correct_index — that is looked up fresh from the quiz at
    # grading time, same rule the rest of the XP system follows.
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Keyed by position ("0"|"1"|"2") -> {"selectedIndex", "correct", "answeredAt"}.
    answers: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "challenge_date", name="uq_daily_challenges_user_date"),
    )
