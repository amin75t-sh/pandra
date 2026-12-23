#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Per-flow eligibility queries.

These answer "who could receive step N of flow X right now" and nothing else:
frequency caps, holdout, rollout and priority belong to the planner, which runs
these in priority order and then narrows. Every flow shares the same exclusion
list so a fix lands everywhere at once.
"""
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from backend.app.models.account import UserSettings
from backend.app.models.auth import User
from backend.app.models.billing import Payment, Subscription
from backend.app.models.marketing import MarketingFlow, MarketingSend
from backend.app.models.tutor import TutorSession

FLOW_KEYS = ("profile_incomplete", "expired_paid", "never_chatted", "lapsed")


def _profile_complete():
    return and_(func.coalesce(User.display_name, "") != "",
                func.coalesce(User.grade, "") != "",
                func.coalesce(User.field, "") != "")


def _common_filters(now: datetime) -> list:
    active_sub = select(Subscription.id).where(
        Subscription.user_id == User.id,
        Subscription.status == "active",
        Subscription.ends_at > now).exists()
    recent_payment = select(Payment.id).where(
        Payment.user_id == User.id,
        Payment.status == "paid",
        Payment.created_at >= now - timedelta(days=30)).exists()
    opted_out = select(UserSettings.user_id).where(
        UserSettings.user_id == User.id,
        UserSettings.smart_reminders.is_(False)).exists()
    return [
        User.is_active.is_(True),
        or_(User.is_admin.is_(None), User.is_admin.is_(False)),
        # Never message a signup that is still in its first day.
        User.created_at <= now - timedelta(days=1),
        ~opted_out,
        ~active_sub,
        ~recent_payment,
    ]


def _flow_filters(flow_key: str, cutoff: datetime, now: datetime) -> list:
    if flow_key == "profile_incomplete":
        return [~_profile_complete(), User.created_at <= cutoff]
    if flow_key == "never_chatted":
        no_session = select(TutorSession.id).where(
            TutorSession.user_id == User.id).exists()
        return [_profile_complete(), ~no_session, User.created_at <= cutoff]
    if flow_key == "expired_paid":
        latest_end = (select(func.max(Subscription.ends_at))
                      .where(Subscription.user_id == User.id)
                      .scalar_subquery())
        return [latest_end.isnot(None), latest_end <= cutoff]
    if flow_key == "lapsed":
        return [User.last_learning_at.isnot(None),
                User.last_learning_at <= cutoff]
    raise ValueError(f"unknown marketing flow: {flow_key}")


def _campaign_holdout_subquery(db: Session):
    """Users in a campaign holdout group must never receive the legacy flows
    either; returns None when the campaign tables do not exist yet (old DBs)."""
    try:
        from sqlalchemy import inspect as sa_inspect
        from backend.app.models.campaigns import CampaignMembership
        if not db.get_bind().dialect.has_table(db.connection(), "campaign_memberships"):
            return None
        return select(CampaignMembership.user_id).where(
            CampaignMembership.cohort == "holdout")
    except Exception:  # noqa: BLE001
        return None


def eligible_user_ids(db: Session, flow_key: str, step_index: int,
                      delay_days: int, now: datetime) -> list[str]:
    """User ids that may receive this step now, exclusions applied."""
    flow = db.query(MarketingFlow).filter_by(key=flow_key).one_or_none()
    if flow is None:
        return []
    cutoff = now - timedelta(days=delay_days)
    already_sent = select(MarketingSend.user_id).where(
        MarketingSend.flow_id == flow.id,
        MarketingSend.step_index == step_index)
    stmt = (select(User.id)
            .where(*_common_filters(now), *_flow_filters(flow_key, cutoff, now))
            .where(~User.id.in_(already_sent))
            .order_by(User.id))
    holdout = _campaign_holdout_subquery(db)
    if holdout is not None:
        stmt = stmt.where(~User.id.in_(holdout))
    return [uid for (uid,) in db.execute(stmt).all()]
