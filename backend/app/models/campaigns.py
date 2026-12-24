#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Campaign engine schema (C1/C2/L1/L2/R1).

Separate from the legacy `marketing_*` win-back tables: the four legacy flows
keep running untouched, while new campaigns are versioned, audience-templated,
multi-channel (inbox+push or SMS), and measured against a stable holdout.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text,
    UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


CAMPAIGN_STATUSES = ("draft", "simulated", "scheduled", "active", "paused", "ended")
CAMPAIGN_CHANNELS = ("inbox_push", "sms")
MEMBERSHIP_COHORTS = ("treatment", "holdout")
MEMBERSHIP_STATUSES = ("active", "exited", "completed", "expired")


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    template_key: Mapped[str] = mapped_column(String(40), index=True)
    title_fa: Mapped[str] = mapped_column(String(160))
    goal: Mapped[str] = mapped_column(String(160))
    exit_event: Mapped[str] = mapped_column(String(60))
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="draft", nullable=False)
    # Published version is immutable; edits stay in the next draft version.
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    draft_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    holdout_percent: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    rollout_percent: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    window_start_hour: Mapped[int] = mapped_column(Integer, default=17, nullable=False)
    window_end_hour: Mapped[int] = mapped_column(Integer, default=21, nullable=False)
    start_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    end_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    deadline_hours: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sms_enabled: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, default=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    paused_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Pending edits to campaign-level fields while a published version is live.
    # They never touch the live row until the next version is published.
    draft_config: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    paused_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_simulated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    __table_args__ = (
        Index("campaigns_status_priority_idx", "status", "priority"),
    )


class CampaignStep(Base):
    __tablename__ = "campaign_steps"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(16), default="inbox_push", nullable=False)
    # For inbox_push: hours after the campaign anchor. For sms: minimum hours
    # after the previous inbox_push step's ACTUAL sent_at.
    delay_hours: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    title: Mapped[str] = mapped_column(String(160), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    path: Mapped[str] = mapped_column(String(200), default="/app/tutor")
    sms_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("campaign_id", "version", "step_index",
                         name="uq_campaign_steps_version_step"),
    )


class CampaignVersion(Base):
    __tablename__ = "campaign_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("campaign_id", "version", name="uq_campaign_versions_version"),
    )


class CampaignMembership(Base):
    __tablename__ = "campaign_memberships"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    cohort: Mapped[str] = mapped_column(String(10), default="treatment", nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="active", nullable=False)
    anchor_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    entry_reason: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    entered_at: Mapped[datetime] = mapped_column(DateTime, default=_now, nullable=False)
    exited_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    exit_reason: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    exit_event: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)

    __table_args__ = (
        UniqueConstraint("campaign_id", "user_id", name="uq_campaign_membership_user"),
        Index("campaign_memberships_campaign_status_idx", "campaign_id", "status"),
    )


class CampaignDelivery(Base):
    __tablename__ = "campaign_deliveries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    membership_id: Mapped[str] = mapped_column(
        ForeignKey("campaign_memberships.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    step_id: Mapped[str] = mapped_column(ForeignKey("campaign_steps.id"), index=True)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="queued", nullable=False)
    scheduled_for: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    provider_message_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    provider_name: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    notification_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    push_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    push_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("membership_id", "step_index", "channel",
                         name="uq_campaign_delivery_membership_step"),
        Index("campaign_deliveries_status_scheduled_idx", "status", "scheduled_for"),
        Index("campaign_deliveries_user_status_idx", "user_id", "status"),
    )


class CampaignEvent(Base):
    __tablename__ = "campaign_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[str] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    membership_id: Mapped[Optional[str]] = mapped_column(
        String(36), nullable=True, index=True)
    delivery_id: Mapped[Optional[str]] = mapped_column(
        String(36), nullable=True, index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    event_name: Mapped[str] = mapped_column(String(40), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    meta: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("membership_id", "event_name",
                         name="uq_campaign_events_membership"),
        UniqueConstraint("delivery_id", "event_name",
                         name="uq_campaign_events_delivery"),
    )


class CampaignAudit(Base):
    __tablename__ = "campaign_audit"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    campaign_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    detail: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class SmsConsent(Base):
    __tablename__ = "sms_consents"
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    consented_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
