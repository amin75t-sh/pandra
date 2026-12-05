#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for phone/OTP authentication (users, otp codes, tokens)."""
import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Integer, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Staff flag for the admin panel (backend/app/admin). Nullable on purpose:
    # `_sync_missing_columns` can only add nullable columns to an existing table,
    # and NULL reads falsy — so every pre-existing row stays a non-admin without
    # a migration, which is the safe default for a permission flag.
    is_admin: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, default=False)
    # Which slice of the panel that staff member may see (backend/app/admin/roles.py).
    # Nullable and unconstrained because `_sync_missing_columns` can only add
    # nullable columns; an unset or unrecognised value resolves to NO tiers, so a
    # new admin is powerless until someone names their role. The one exception is
    # the backfill in `init_db`, which promotes admins that predate this column —
    # see `_backfill_admin_roles`.
    admin_role: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # reserved for the (deferred) profile-setup step — nullable for now
    display_name: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    grade: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    field: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Newest real learning action (not a login). Stamped by ProgressService,
    # LearningRewardService and FinalExamService; read by the win-back segments.
    # Nullable so `_sync_missing_columns` can add it to a live table.
    last_learning_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, index=True)


class OtpCode(Base):
    __tablename__ = "otp_codes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    code_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
