#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy model for user notifications.

Minimal, creation-first — the list/dismiss endpoints already exist in the Flask
stub `server/`; this backend only needs to *write* a row when a background
roadmap finishes. Read endpoints are a separate follow-up.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import String, Text, Boolean, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40))          # e.g. "roadmap_ready"
    title: Mapped[str] = mapped_column(Text)
    payload: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    # When the delayed push for this row went out (or was attempted). Null means
    # the one-shot timer has not run yet; the job also skips rows already read,
    # so a learner who opens the thing never gets the push.
    pushed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
