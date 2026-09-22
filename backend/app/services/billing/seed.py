#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Idempotent seeding of the free plan.

A learner with no subscription reads their caps from the live `is_free` Plan
row, so exactly one such row must always exist — otherwise an unsubscribed user
has no entitlement at all and the whole app locks. Seeding it (rather than
hard-coding free caps) is also what puts free-tier tuning in the admin panel.
"""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.billing import Plan

log = logging.getLogger("billing")

FREE_PLAN_KEY = "free"

# Starting caps. Staff retunes these in the panel; they are only the values a
# brand-new database begins with.
_FREE_LIMITS = {
    "tutor.message":    {"daily": 10, "monthly": 150},
    "roadmap.generate": {"daily": 1,  "monthly": 10},
    "roadmap.node":     {"daily": 3,  "monthly": 30},
}


def seed_free_plan(db: Session) -> Plan:
    """Create the free plan if it is missing; never overwrite staff's edits."""
    existing = db.execute(
        select(Plan).where(Plan.key == FREE_PLAN_KEY)).scalar_one_or_none()
    if existing is not None:
        return existing
    plan = Plan(key=FREE_PLAN_KEY, title_fa="رایگان", is_free=True,
                price_rials=0, duration_days=0, sort_order=0,
                limits=dict(_FREE_LIMITS), gateway_skus={})
    db.add(plan)
    db.commit()
    db.refresh(plan)
    log.warning("billing: seeded the free plan")
    return plan
