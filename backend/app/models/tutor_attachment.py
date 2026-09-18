#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One image a student attached to a Tutor message.

The row is created by the upload endpoint with `message_id` still NULL — the
student may pick an image and never send it. A periodic sweep removes rows (and
files) that stayed unlinked for 24h. Once linked, the attachment lives and dies
with its message, and therefore with its session.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TutorAttachment(Base):
    __tablename__ = "tutor_attachments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # NULL until the upload is actually used by a message.
    message_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("tutor_messages.id", ondelete="CASCADE"), nullable=True, index=True)
    mime: Mapped[str] = mapped_column(String(40))
    bytes: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    # See TutorMessage.attachments: the ORM relationship's delete-orphan
    # cascade is what removes this row when its message (and transitively its
    # session) is deleted through TutorRepository — the FK's ondelete="CASCADE"
    # is inert because this app never enables SQLite foreign key enforcement.
    message: Mapped[Optional["TutorMessage"]] = relationship(back_populates="attachments")
