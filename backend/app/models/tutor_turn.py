#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Idempotent tutor turn receipts for exactly-once charging and message pairing."""
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import Date, DateTime, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TutorTurn(Base):
    __tablename__ = "tutor_turns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # processing | waiting | done | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="processing", index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    session_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    user_message_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    ai_message_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    attachment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    voice_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)

    charge_feature: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    charge_ref: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    charge_day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    waiting_payload: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    cached_reading: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "request_id", name="uq_tutor_turn_user_request"),
    )
