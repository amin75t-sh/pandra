#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Win-back marketing schema: flow/step configuration, an auditable send log,
and click events.

Configuration lives in the database (not an env flag) so staff can turn a flow
off, change its copy or widen its rollout without a deploy. `mode` is the only
kill switch: `off` means the tick skips the flow entirely.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


FLOW_MODES = ("off", "dry_run", "live")
SEND_STATUSES = ("holdout", "dry_run", "queued", "sending", "sent",
                 "failed", "skipped")


class MarketingFlow(Base):
    __tablename__ = "marketing_flows"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    title_fa: Mapped[str] = mapped_column(String(120))
    # off | dry_run | live — seeded "off"; there is deliberately no env flag.
    mode: Mapped[str] = mapped_column(String(10), default="off", nullable=False)
    # Lower runs first when one user qualifies for several flows.
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    holdout_percent: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    rollout_percent: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    # Set when mode becomes live; the auto-pause guard needs an age to judge.
    live_since: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    paused_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Audience template this legacy flow maps to in the campaign vocabulary.
    template_key: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class MarketingStep(Base):
    __tablename__ = "marketing_steps"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    flow_id: Mapped[str] = mapped_column(
        ForeignKey("marketing_flows.id", ondelete="CASCADE"), index=True)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    # Days after the flow's anchor (signup, subscription end, last learning).
    delay_days: Mapped[int] = mapped_column(Integer, nullable=False)
    push_title: Mapped[str] = mapped_column(String(80))
    push_body: Mapped[str] = mapped_column(String(200))
    inbox_title: Mapped[str] = mapped_column(String(120))
    inbox_body: Mapped[str] = mapped_column(Text)
    path: Mapped[str] = mapped_column(String(200))
    # Bamboo deposited at delivery; 0 = no grant (all but the 30-day step).
    grant_credits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("flow_id", "step_index",
                         name="uq_marketing_steps_flow_step"),
    )


class MarketingSend(Base):
    """One planned/sent message. The row is the audit trail; `status` says how
    far it got. `holdout` rows are control assignments and are never delivered."""
    __tablename__ = "marketing_sends"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    flow_id: Mapped[str] = mapped_column(
        ForeignKey("marketing_flows.id", ondelete="CASCADE"), index=True)
    step_id: Mapped[str] = mapped_column(ForeignKey("marketing_steps.id"))
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="queued", nullable=False)
    channel: Mapped[str] = mapped_column(String(12), default="both", nullable=False)
    scheduled_for: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Deliberately not an FK: the learner may dismiss the inbox row, and that
    # must not erase or break the campaign record.
    notification_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "flow_id", "step_index",
                         name="uq_marketing_sends_user_flow_step"),
        Index("marketing_sends_flow_status_idx", "flow_id", "status"),
        Index("marketing_sends_user_created_idx", "user_id", "created_at"),
    )


class MarketingEvent(Base):
    """Engagement events tied to a send; today only `clicked`."""
    __tablename__ = "marketing_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    send_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("marketing_sends.id", ondelete="SET NULL"), nullable=True, index=True)
    event_name: Mapped[str] = mapped_column(String(40), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    meta: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("send_id", "event_name",
                         name="uq_marketing_events_send_event"),
    )
