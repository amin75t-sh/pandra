#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Audit trail for the staff admin panel (PRD §8.2).

One row per staff action that touched data a learner would not expect a stranger
to see, or that changed a row. Deliberately its own table rather than a log line:
§8.2 asks for an auditable record, and "grep the container logs" stops being one
the first time a container is replaced.

Retention is the PRD's «audit دسترسی: حداقل یک سال», enforced by whatever prunes
the table, not by the writer.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import String, DateTime, Index
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AdminAuditLog(Base):
    """Who did what, to which row, when.

    No ForeignKey on `actor_user_id`: an audit row must outlive the staff account
    it describes, and `ON DELETE CASCADE` on a deleted admin would erase exactly
    the history an audit exists to keep.
    """

    __tablename__ = "admin_audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    actor_user_id: Mapped[str] = mapped_column(String(36), index=True)
    actor_phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # The role AT THE TIME of the action. Copied, not joined: a later demotion
    # must not rewrite what this person was allowed to do back then.
    actor_role: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # "read" | "create" | "edit" | "delete" | "denied"
    action: Mapped[str] = mapped_column(String(16), index=True)
    # starlette_admin's view identity, e.g. "tutor-message"
    view_identity: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    tier: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    # Primary key of the row touched; NULL for a list-level action.
    row_pk: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    client_ip: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    # Short free text: why a `denied` happened, or which fields an edit changed.
    detail: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)


# The two questions an audit gets asked: "what did this person do" and
# "who touched this row".
Index("ix_admin_audit_actor_time", AdminAuditLog.actor_user_id, AdminAuditLog.created_at)
Index("ix_admin_audit_view_row", AdminAuditLog.view_identity, AdminAuditLog.row_pk)
