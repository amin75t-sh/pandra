#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Who the planner is allowed to message, per flow."""
import itertools
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth      # noqa: F401
import backend.app.models.account   # noqa: F401
import backend.app.models.tutor     # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.billing   # noqa: F401
import backend.app.models.marketing  # noqa: F401
from backend.app.models.account import UserSettings
from backend.app.models.auth import User
from backend.app.models.billing import Payment, Subscription
from backend.app.models.marketing import MarketingFlow
from backend.app.models.tutor import TutorSession
from backend.app.services.marketing.seed import seed_marketing_flows
from backend.app.services.marketing.segments import eligible_user_ids

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

NOW = datetime(2026, 12, 5, 12, 0)
_phones = itertools.count(1)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db():
    session = _TestSession()
    try:
        session.add(MarketingFlow(key="profile_incomplete", title_fa="پروفایل"))
        session.add(MarketingFlow(key="expired_paid", title_fa="اشتراک"))
        session.add(MarketingFlow(key="never_chatted", title_fa="هرگز"))
        session.add(MarketingFlow(key="lapsed", title_fa="ساکت"))
        session.commit()
        yield session
    finally:
        session.close()


def mk_user(db, *, created_at=None, **kw):
    u = User(phone=f"+9891900{next(_phones):05d}",
             created_at=created_at or NOW - timedelta(days=5), **kw)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def complete(u):
    u.display_name = "سارا"
    u.grade = "10"
    u.field = "riazi"
    return u


def test_profile_incomplete_needs_age_and_missing_fields(db):
    fresh = mk_user(db, created_at=NOW - timedelta(hours=2))
    empty = mk_user(db, created_at=NOW - timedelta(days=2))
    done = mk_user(db, created_at=NOW - timedelta(days=2))
    complete(done)
    db.commit()
    ids = eligible_user_ids(db, "profile_incomplete", 1, 1, NOW)
    assert empty.id in ids
    assert fresh.id not in ids and done.id not in ids


def test_never_chatted_requires_complete_profile_and_no_sessions(db):
    chatted = complete(mk_user(db))
    db.add(TutorSession(user_id=chatted.id, subject="ریاضی"))
    idle = complete(mk_user(db))
    incomplete = mk_user(db)
    db.commit()
    ids = eligible_user_ids(db, "never_chatted", 1, 2, NOW)
    assert idle.id in ids
    assert chatted.id not in ids and incomplete.id not in ids


def test_expired_paid_uses_latest_subscription_end(db):
    expired = mk_user(db, created_at=NOW - timedelta(days=90))
    db.add(Subscription(user_id=expired.id, plan_id="pro", plan_key_snapshot="pro",
                        ends_at=NOW - timedelta(days=3)))
    active = mk_user(db, created_at=NOW - timedelta(days=90))
    db.add(Subscription(user_id=active.id, plan_id="pro", plan_key_snapshot="pro",
                        ends_at=NOW + timedelta(days=10)))
    renewed = mk_user(db, created_at=NOW - timedelta(days=90))
    db.add(Subscription(user_id=renewed.id, plan_id="pro", plan_key_snapshot="pro",
                        ends_at=NOW - timedelta(days=20)))
    db.add(Subscription(user_id=renewed.id, plan_id="pro", plan_key_snapshot="pro",
                        ends_at=NOW + timedelta(days=20)))
    too_fresh = mk_user(db, created_at=NOW - timedelta(days=90))
    db.add(Subscription(user_id=too_fresh.id, plan_id="pro", plan_key_snapshot="pro",
                        ends_at=NOW - timedelta(days=1)))
    db.commit()
    ids = eligible_user_ids(db, "expired_paid", 1, 2, NOW)
    assert expired.id in ids
    assert active.id not in ids  # active subscription
    assert renewed.id not in ids  # renewed, so the old end is not the latest
    assert too_fresh.id not in ids  # ended 1 day ago, step waits 2


def test_lapsed_never_includes_null_last_learning(db):
    never = mk_user(db, last_learning_at=None)
    stale = mk_user(db, last_learning_at=NOW - timedelta(days=8))
    recent = mk_user(db, last_learning_at=NOW - timedelta(days=3))
    ids = eligible_user_ids(db, "lapsed", 1, 7, NOW)
    assert stale.id in ids
    assert never.id not in ids and recent.id not in ids


def test_common_exclusions(db):
    base = dict(last_learning_at=NOW - timedelta(days=30))
    admin = mk_user(db, is_admin=True, **base)
    opted_out = mk_user(db, **base)
    db.add(UserSettings(user_id=opted_out.id, smart_reminders=False))
    active = mk_user(db, **base)
    db.add(Subscription(user_id=active.id, plan_id="pro", plan_key_snapshot="pro",
                        ends_at=NOW + timedelta(days=10)))
    recent_payer = mk_user(db, **base)
    db.add(Payment(user_id=recent_payer.id, amount_rials=1000, gateway="mock",
                   status="paid", created_at=NOW - timedelta(days=3)))
    newborn = mk_user(db, created_at=NOW - timedelta(hours=2), **base)
    ok = mk_user(db, **base)
    db.commit()
    ids = eligible_user_ids(db, "lapsed", 1, 7, NOW)
    assert ok.id in ids
    for excluded in (admin, opted_out, active, recent_payer, newborn):
        assert excluded.id not in ids


def test_an_already_sent_step_is_not_offered_again(db):
    from backend.app.models.marketing import MarketingSend, MarketingStep
    flow = db.query(MarketingFlow).filter_by(key="lapsed").one()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/home")
    db.add(step)
    user = mk_user(db, last_learning_at=NOW - timedelta(days=30))
    db.add(MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent"))
    db.commit()
    assert user.id not in eligible_user_ids(db, "lapsed", 1, 7, NOW)
