#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Billing schema + idempotent free-plan seeding."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import Plan, Subscription, Payment, UsageCounter
from backend.app.services.billing.seed import seed_free_plan, FREE_PLAN_KEY

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _fresh():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def test_seed_free_plan_is_idempotent():
    db = _Session()
    first = seed_free_plan(db)
    second = seed_free_plan(db)
    assert first.id == second.id
    assert db.query(Plan).filter_by(key=FREE_PLAN_KEY).count() == 1
    assert first.is_free is True
    assert first.is_archived is False
    db.close()


def test_seeded_free_plan_grants_chat_image_and_roadmap_only():
    """The four free keys come from the spec; the other three must be absent,
    because a missing key is what a hard lock *is*."""
    db = _Session()
    plan = seed_free_plan(db)
    assert set(plan.limits) == {
        "tutor.message", "tutor.image_read", "roadmap.generate", "roadmap.node"}
    for caps in plan.limits.values():
        assert caps == {}  # bamboo mode: gates open, paid from bamboo
    assert plan.welcome_credits == 30 and plan.period_credits == 10
    db.close()


def test_seeded_free_plan_keys_come_from_the_feature_registry_not_literals():
    """`_FREE_LIMITS` used to spell its keys out as string literals -- the
    only string-literal leak of the registry in the backend. A registry
    rename in features.py would then leave the seeded free plan carrying
    unregistered keys, which `EntitlementService` reads as "absent" -- a
    hard lock for every unsubscribed learner. Now that the seed imports the
    same constants `PlanView.validate_limits` checks plan edits against,
    this can only ever hold or fail together with the registry."""
    from backend.app.services.billing.features import (
        FEATURE_KEYS, ROADMAP_GENERATE, ROADMAP_NODE, TUTOR_IMAGE_READ,
        TUTOR_MESSAGE)
    db = _Session()
    plan = seed_free_plan(db)
    assert set(plan.limits) == {
        TUTOR_MESSAGE, TUTOR_IMAGE_READ, ROADMAP_GENERATE, ROADMAP_NODE}
    assert set(plan.limits) <= FEATURE_KEYS
    db.close()


def test_payment_gateway_ref_is_unique_per_gateway():
    db = _Session()
    db.add(User(id="u1", phone="+989120000001"))
    db.add(Payment(user_id="u1", plan_id="p1", amount_rials=1000,
                   gateway="zarinpal", gateway_ref="A1", channel="web"))
    db.commit()
    db.add(Payment(user_id="u1", plan_id="p1", amount_rials=1000,
                   gateway="zarinpal", gateway_ref="A1", channel="web"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.close()


def test_same_ref_on_a_different_gateway_is_allowed():
    db = _Session()
    db.add(User(id="u1", phone="+989120000001"))
    db.add(Payment(user_id="u1", plan_id="p1", amount_rials=1000,
                   gateway="zarinpal", gateway_ref="A1", channel="web"))
    db.add(Payment(user_id="u1", plan_id="p1", amount_rials=1000,
                   gateway="mock", gateway_ref="A1", channel="web"))
    db.commit()
    assert db.query(Payment).count() == 2
    db.close()


def test_usage_counter_is_unique_per_user_feature_day():
    from datetime import date
    db = _Session()
    db.add(User(id="u1", phone="+989120000001"))
    db.add(UsageCounter(user_id="u1", feature_key="tutor.message",
                        day=date(2026, 9, 22), count=1))
    db.commit()
    db.add(UsageCounter(user_id="u1", feature_key="tutor.message",
                        day=date(2026, 9, 22), count=1))
    with pytest.raises(IntegrityError):
        db.commit()
    db.close()


def test_subscription_carries_snapshots_independent_of_the_plan_row():
    from datetime import datetime, timedelta, timezone
    db = _Session()
    db.add(User(id="u1", phone="+989120000001"))
    plan = Plan(id="p1", key="pro-1m", title_fa="حرفه‌ای یک‌ماهه", is_free=False,
                price_rials=500_000, duration_days=30,
                limits={"tutor.message": {"daily": 100, "monthly": 2000}})
    db.add(plan)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(Subscription(user_id="u1", plan_id="p1", status="active",
                        starts_at=now, ends_at=now + timedelta(days=30),
                        source="payment", plan_key_snapshot="pro-1m",
                        price_rials_snapshot=500_000,
                        limits_snapshot={"tutor.message": {"daily": 100, "monthly": 2000}}))
    db.commit()
    # the admin later halves the live plan's cap
    plan.limits = {"tutor.message": {"daily": 50, "monthly": 1000}}
    db.commit()
    sub = db.query(Subscription).one()
    assert sub.limits_snapshot["tutor.message"]["daily"] == 100
    db.close()
