#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy model for frontend (PWA) releases.

One row per frontend build that has ever been deployed. Rows are written by the
frontend container itself on startup (POST /internal/app-releases), never typed
by hand, so every deploy shows up here without anyone remembering to add it.
Staff only edit two things in the panel: whether a release is mandatory, and
the "what's new" text the update sheet shows.

`version` is the build id baked into the bundle — a UTC timestamp first
(`YYYYMMDDHHMMSS`, optionally `-<git sha>`), so plain string order is build
order. `deployed_at` is when that build last went live: re-registering an older
build after a rollback bumps it, which is what makes it "latest" again.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AppRelease(Base):
    __tablename__ = "app_releases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    version: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # Clients on any build older than a forced release must update before they
    # can keep using the app — even if a later, optional release is the latest.
    is_force: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    deployed_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
