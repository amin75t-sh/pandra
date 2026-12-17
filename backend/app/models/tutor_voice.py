#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One voice recording a student attached to a Tutor message.

Mirrors `TutorAttachment`: created unlinked (`message_id` NULL) on upload, then
linked to the user's `TutorMessage` once transcription + message creation
succeed. Once linked, it lives and dies with its message and session.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TutorVoice(Base):
    __tablename__ = "tutor_voices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("tutor_messages.id", ondelete="CASCADE"), nullable=True, index=True)
    mime: Mapped[str] = mapped_column(String(40))
    ext: Mapped[str] = mapped_column(String(8))
    bytes: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    waveform: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    message: Mapped[Optional["TutorMessage"]] = relationship(back_populates="voices")
