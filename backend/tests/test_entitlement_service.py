#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Entitlement resolution and the 402 contract."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
from backend.app.errors import APIError
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import Plan, Subscription
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.billing.entitlement_service import EntitlementService

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"tutor.message": {"daily": 2, "monthly": 3},
                       "roadmap.generate": {"daily": None, "monthly": None}}))
    s.commit()
    yield s
    s.close()


def _subscribe(db, limits):
    now = datetime.utcnow()
    db.add(Plan(id="pro1", key="pro-1m", title_fa="حرفه‌ای", is_free=False,
                limits={"tutor.message": {"daily": 1, "monthly": 1}}))
    db.add(Subscription(user_id="u1", plan_id="pro1", status="active",
                        starts_at=now - timedelta(days=1),
                        ends_at=now + timedelta(days=29), source="payment",
                        plan_key_snapshot="pro-1m", price_rials_snapshot=1,
                        limits_snapshot=limits))
    db.commit()


def _other_month_days(exclude: date, count: int) -> list[date]:
    """`count` distinct Tehran-calendar days in `exclude`'s Jalali month, none
    of them `exclude` itself. The monthly sum is `day BETWEEN start AND end`
    with no past/future distinction, so picking days from anywhere else in the
    month — not necessarily before `exclude` — is enough to build up monthly
    usage without touching `exclude`'s own daily counter."""
    start, end = windows.jalali_month_bounds(exclude)
    days = []
    d = start
    while d <= end and len(days) < count:
        if d != exclude:
            days.append(d)
        d += timedelta(days=1)
    assert len(days) == count, "Jalali month too short for this test's fixture"
    return days


def test_unsubscribed_user_reads_the_live_free_plan(db):
    limits = EntitlementService(db).limits_for("u1")
    assert limits["tutor.message"]["daily"] == 2


def test_editing_the_free_plan_takes_effect_immediately(db):
    svc = EntitlementService(db)
    plan = db.query(Plan).filter_by(key="free").one()
    plan.limits = {"tutor.message": {"daily": 7, "monthly": 70}}
    db.commit()
    assert svc.limits_for("u1")["tutor.message"]["daily"] == 7


def test_subscriber_reads_the_snapshot_not_the_live_plan(db):
    _subscribe(db, {"tutor.message": {"daily": 50, "monthly": 500}})
    # the live pro plan says 1/1; the snapshot says 50/500 and must win
    assert EntitlementService(db).limits_for("u1")["tutor.message"]["daily"] == 50


def test_missing_key_is_a_hard_lock(db):
    with pytest.raises(APIError) as e:
        EntitlementService(db).check("u1", "tutor.image_read")
    assert e.value.status_code == 402
    assert e.value.code == "PLAN_REQUIRED"


def test_null_cap_is_unlimited(db):
    svc = EntitlementService(db)
    for _ in range(50):
        svc.consume("u1", "roadmap.generate")
    svc.check("u1", "roadmap.generate")   # must not raise


def test_daily_cap_raises_quota_exceeded_with_details(db):
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    svc.consume("u1", "tutor.message")
    with pytest.raises(APIError) as e:
        svc.check("u1", "tutor.message")
    err = e.value
    assert err.status_code == 402
    assert err.code == "QUOTA_EXCEEDED"
    assert err.details["feature"] == "tutor.message"
    assert err.details["scope"] == "daily"
    assert err.details["limit"] == 2
    assert err.details["used"] == 2
    assert err.details["resets_at"]


def test_monthly_cap_raises_quota_exceeded_with_details(db):
    # tutor.message: daily=2, monthly=3. Spend 3 units on three OTHER days in
    # the same Jalali month, keeping today's own daily counter at 0, so only
    # the monthly window is over cap.
    repo = BillingRepository(db)
    today = windows.tehran_today()
    for d in _other_month_days(today, 3):
        repo.bump("u1", "tutor.message", d, 1)

    svc = EntitlementService(db)
    with pytest.raises(APIError) as e:
        svc.check("u1", "tutor.message")
    err = e.value
    assert err.status_code == 402
    assert err.code == "QUOTA_EXCEEDED"
    assert err.details["feature"] == "tutor.message"
    assert err.details["scope"] == "monthly"
    assert err.details["limit"] == 3
    assert err.details["used"] == 3
    assert err.details["resets_at"] == windows.next_monthly_reset().isoformat()
    # Not asserting resets_at != next_daily_reset(): on the last day of the
    # Jalali month the two instants coincide exactly, so that comparison
    # would be flaky depending on the run date rather than wrong.


def test_both_caps_exhausted_reports_the_scope_that_actually_governs(db):
    # daily=2, monthly=3. Spend the daily cap today (2), then one more unit on
    # a different day in the same month so the monthly sum also reaches 3.
    # Both windows are now spent on the same check() call. Reporting the
    # first-exceeded scope (daily, "back tomorrow") would be false: tomorrow
    # the daily counter resets, but the monthly one is still spent for weeks.
    # The correct answer is the scope whose reset is LATEST — monthly.
    repo = BillingRepository(db)
    today = windows.tehran_today()
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    svc.consume("u1", "tutor.message")
    other_day = _other_month_days(today, 1)[0]
    repo.bump("u1", "tutor.message", other_day, 1)

    with pytest.raises(APIError) as e:
        svc.check("u1", "tutor.message")
    err = e.value
    assert err.code == "QUOTA_EXCEEDED"
    assert err.details["scope"] == "monthly"
    assert err.details["resets_at"] == windows.next_monthly_reset().isoformat()


def test_a_failed_check_does_not_consume(db):
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    svc.consume("u1", "tutor.message")
    with pytest.raises(APIError):
        svc.consume("u1", "tutor.message")
    from backend.app.repositories.billing_repository import BillingRepository
    from backend.app.services.billing import windows
    daily, _ = BillingRepository(db).used("u1", "tutor.message", windows.tehran_today())
    assert daily == 2


def test_refund_gives_the_unit_back(db):
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    svc.consume("u1", "tutor.message")
    svc.refund("u1", "tutor.message")
    svc.check("u1", "tutor.message")   # must not raise


def test_consume_bump_first_closes_the_race_check_then_bump_had(db, monkeypatch):
    """The spec's §6 concurrency scenario, and why this is NOT that test.

    A real TOCTOU race needs two overlapping calls where BOTH read the
    pre-write state before EITHER writes (e.g. check_A, check_B, bump_A,
    bump_B). That interleaving requires genuine concurrent execution to
    produce honestly. This suite runs every test against one SQLite
    connection (`StaticPool`, one physical connection shared by every
    session), which serializes every statement regardless of what Python
    code drives it — the same limitation `payment_by_ref_for_update`'s
    docstring already documents for its `FOR UPDATE` lock (only real
    concurrency on PostgreSQL proves that one). Two *sequential* calls to
    either the old `consume()` or the new one enforce a cap identically —
    for a single caller, "used_before >= limit" (the old check) and
    "used_before + 1 > limit" (the new post-bump compare) are the same
    boolean for any integer `used_before` — so no sequential test can show
    daily/monthly enforcement differing between them. Writing one that
    merely calls `consume()` twice and asserts the second is denied would
    pass against the OLD code too; that is a test that only looks like a
    concurrency regression test, which the brief explicitly asked not to
    write. Saying so plainly here, instead.

    What this test proves instead is the actual structural change that
    closes the window: the old `consume()` delegated its enforcement
    decision to `check()` — a plain read with no write, wide open to being
    called twice by two racers before either commits. The new `consume()`
    must not do that at all; it decides from `bump()`'s own return value,
    which is already durable. Make `check()` explode if called, and confirm
    `consume()` still works — proving it no longer goes through the
    vulnerable read.
    """
    def _must_not_be_called(*a, **k):
        raise AssertionError(
            "consume() must not call check() -- that reintroduces the "
            "read-then-write gap two racers could both pass through")

    monkeypatch.setattr(EntitlementService, "check", _must_not_be_called)
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")   # must not raise AssertionError


def test_consume_refunds_a_monthly_overrun_after_the_bump(db):
    """The monthly scope is a SUM re-read after the daily bump already
    landed, not a second atomic UPSERT — see `consume()`'s docstring for why
    that can over-deny (never over-grant) under real concurrency. This
    exercises the one side of that path a single-connection test CAN show
    deterministically: a monthly total already at cap from other days, plus
    this call's own (individually fine) daily bump, is detected after the
    fact and refunded rather than silently let through."""
    plan = db.query(Plan).filter_by(key="free").one()
    plan.limits = {"tutor.message": {"daily": 100, "monthly": 2}}
    db.commit()
    repo = BillingRepository(db)
    today = windows.tehran_today()
    other_day = _other_month_days(today, 1)[0]
    repo.bump("u1", "tutor.message", other_day, 2)  # monthly already at cap

    svc = EntitlementService(db)
    with pytest.raises(APIError) as e:
        svc.consume("u1", "tutor.message")
    err = e.value
    assert err.code == "QUOTA_EXCEEDED"
    assert err.details["scope"] == "monthly"
    assert err.details["limit"] == 2
    # refunded: today's daily counter must be back to 0, not left at 1
    assert repo.used("u1", "tutor.message", today)[0] == 0


def test_an_unknown_feature_key_raises_rather_than_locking_silently(db):
    with pytest.raises(ValueError):
        EntitlementService(db).check("u1", "tutor.mesage")


def test_snapshot_reports_every_registry_key(db):
    from backend.app.services.billing.features import FEATURE_KEYS
    snap = EntitlementService(db).snapshot("u1")
    assert set(snap["features"]) == set(FEATURE_KEYS)
    assert snap["features"]["tutor.image_read"]["locked"] is True
    assert snap["features"]["tutor.message"]["locked"] is False
    assert snap["features"]["tutor.message"]["daily"]["limit"] == 2
    assert snap["plan"]["key"] == "free"
    # roadmap.generate has null caps in the fixture — "unlimited" and "locked"
    # must be provably different shapes to the frontend.
    assert snap["features"]["roadmap.generate"]["locked"] is False
    assert snap["features"]["roadmap.generate"]["daily"]["limit"] is None
    assert snap["features"]["roadmap.generate"]["monthly"]["limit"] is None
