#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for student-to-student referrals
(docs/superpowers/specs/2026-10-20-referral-design.md).

`ReferralCode` is one lazily-created share code per user. `Referral` is one row
per invitee (unique `invitee_id`): who invited them, when the invitee activated
and whether the inviter's activation reward was paid. Rewards themselves live in
the credit lots; these rows only record the relationship and its progress.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ReferralCode(Base):
    __tablename__ = "referral_codes"
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(String(6), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Referral(Base):
    __tablename__ = "referrals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    inviter_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # unique: a user has at most one inviter
    invitee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    code: Mapped[str] = mapped_column(String(6))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    inviter_activation_rewarded: Mapped[bool] = mapped_column(Boolean, default=False)
    subscribed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
