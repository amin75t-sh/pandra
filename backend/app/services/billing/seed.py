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
from backend.app.services.billing.features import (
    ROADMAP_GENERATE, ROADMAP_NODE, TUTOR_IMAGE_READ, TUTOR_MESSAGE)

log = logging.getLogger("billing")

FREE_PLAN_KEY = "free"

# Starting caps. Staff retunes these in the panel; they are only the values a
# brand-new database begins with. Keyed off the registry in features.py, not
# string literals — the only other place in the backend that spelled these
# out by hand — so a registry rename can't leave the seeded free plan
# carrying an unregistered key, which reads as "absent" and hard-locks every
# unsubscribed learner out of that feature.
# Free plan v2 is bamboo-mode with no quota ceilings: caps are the open gates
# only, and every use is paid from the 30-welcome / 10-monthly bamboo pool.
# tutor.image_read is a free gate too (bamboo-priced at 2): in bamboo mode a
# key missing from `limits` is a hard 402 lock, so leaving it out made every
# free-plan photo upload fail at /uploads regardless of the learner's bamboo.
_FREE_LIMITS = {
    TUTOR_MESSAGE:    {},
    TUTOR_IMAGE_READ: {},
    ROADMAP_GENERATE: {},
    ROADMAP_NODE:     {},
}


def seed_free_plan(db: Session) -> Plan:
    """Create the free plan if it is missing; never overwrite staff's edits."""
    existing = db.execute(
        select(Plan).where(Plan.key == FREE_PLAN_KEY)).scalar_one_or_none()
    if existing is not None:
        return existing
    plan = Plan(key=FREE_PLAN_KEY, title_fa="رایگان", is_free=True,
                price_rials=0, duration_days=0, sort_order=0,
                welcome_credits=30, period_credits=10,
                limits=dict(_FREE_LIMITS), gateway_skus={})
    db.add(plan)
    db.commit()
    db.refresh(plan)
    log.warning("billing: seeded the free plan")
    return plan
