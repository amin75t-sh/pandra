#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for push notifications: devices, and what was sent.

New tables, no new column on `users`, for the same reason `models/billing.py`
gives: `_sync_missing_columns` can only add nullable columns to a live table.

A device is an *install* of the Android app, not a phone and not a person. It
registers itself anonymously — the app has no session (see
app/pandra_bot/twa-integration.md) — and is bound to a learner later, when the
logged-in web app presents the claim the app minted for it. So `user_id` is
nullable by design: an install nobody has logged into yet still gets the
"everyone" pushes, and only gains a phone number once someone signs in on it.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import String, Integer, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Device(Base):
    """One install of the app, and where Firebase can reach it.

    `secret` is the install's own key: the app fixes it on its first
    registration and must present it on every later one, and it signs the
    claim the web app uses to bind the device. Kept in the clear because the
    claim is an HMAC, which needs the key itself — and it grants nothing
    beyond "this install may name its own push token and owner".
    """
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    install_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    secret: Mapped[str] = mapped_column(String(128))
    # Null once Firebase reports the token dead, so a send never retries it.
    fcm_token: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    platform: Mapped[str] = mapped_column(String(16), default="android", nullable=False)
    app_version: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    linked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class PushMessage(Base):
    """One push a staff member sent from the panel, and how it went.

    Creating a row *is* sending it (see `PushMessageView`), so this table is
    the record of what went out, to whom, and by whose hand — never edited,
    never deleted.

    `target` is "all" or "phone". For "all" the push goes to the `all` topic
    every install subscribes to, and Firebase does not say how many phones
    that reached, so the counts stay null.
    """
    __tablename__ = "push_messages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    # A path inside the web app ("/app/roadmap") the push opens when tapped.
    path: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    target: Mapped[str] = mapped_column(String(12), default="all", nullable=False)
    target_phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="pending", nullable=False)
    sent_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    failed_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
