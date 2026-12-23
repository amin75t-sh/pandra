#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo-mode entitlement: the gate is absolute, caps are ceilings, and every
open use is paid in bamboo. A legacy (quota) plan or subscription keeps
today's behaviour."""
from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.billing import CreditLot, FeatureCreditPrice, Plan, Subscription
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.repositories.credit_repository import _now
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing.features import (
    ADAPTIVE_GENERATE, DAILY_CHALLENGE, FINAL_EXAM_OPEN, ROADMAP_GENERATE,
    ROADMAP_NODE, TUTOR_IMAGE_READ, TUTOR_MESSAGE)

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)

_GATES = {TUTOR_MESSAGE: {}, TUTOR_IMAGE_READ: {}, ROADMAP_GENERATE: {}, ROADMAP_NODE: {}}


@pytest.fixture
def db(monkeypatch):
    # These tests pin the historical (pre-policy-v2) top-up behaviour; keep the
    # v2 boundary in the future so the legacy path is exercised.
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_STARTED_AT",
                        "2099-01-01T00:00:00+00:00")
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               welcome_credits=70, period_credits=20, limits=dict(_GATES)))
    s.add(FeatureCreditPrice(feature_key=TUTOR_MESSAGE, credits=1))
    s.add(FeatureCreditPrice(feature_key=TUTOR_IMAGE_READ, credits=2))
    s.add(FeatureCreditPrice(feature_key=ADAPTIVE_GENERATE, credits=3))
    s.commit()
    yield s
    s.close()


def _free_plan(db) -> Plan:
    return db.query(Plan).filter_by(key="free").one()


def _set_free(db, **fields):
    plan = _free_plan(db)
    for k, v in fields.items():
        setattr(plan, k, v)
    db.commit()


def _no_free_bamboo(db):
    """Still bamboo mode (period_credits set), but nothing granted: balance 0."""
    _set_free(db, welcome_credits=None, period_credits=0)


def _lot(db, source, amount, ref, expires_at=None, subscription_id=None):
    svc = CreditService(db)
    assert svc.add_granted_lot("u1", source, amount, ref, expires_at=expires_at,
                               subscription_id=subscription_id)
    db.commit()
    return svc.repo.lot_by_ref(ref)


def _subscribe(db, limits, period_credits=None) -> Subscription:
    now = _now()
    sub = Subscription(user_id="u1", plan_id="pro", status="active",
                       starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=29),
                       plan_key_snapshot="pro", price_rials_snapshot=1,
                       limits_snapshot=limits, period_credits_snapshot=period_credits)
    db.add(sub)
    db.commit()
    return sub


def _balance(db) -> int:
    return CreditService(db).balance("u1")


def _daily(db, key=TUTOR_MESSAGE) -> int:
    return BillingRepository(db).used("u1", key, windows.tehran_today())[0]


def test_free_learner_spends_welcome_bamboo(db):
    EntitlementService(db).consume("u1", TUTOR_MESSAGE)
    assert _balance(db) == 69
    assert _daily(db) == 1


def test_gate_is_absolute_even_with_bamboo(db):
    _lot(db, "purchase", 100, "purchase:p1")
    svc = EntitlementService(db)
    with pytest.raises(APIError) as e:
        svc.check("u1", ADAPTIVE_GENERATE)
    assert e.value.code == "PLAN_REQUIRED"
    with pytest.raises(APIError) as e:
        svc.consume("u1", ADAPTIVE_GENERATE)
    assert e.value.code == "PLAN_REQUIRED"
    assert _balance(db) == 170
    assert _daily(db, ADAPTIVE_GENERATE) == 0


def test_unpriced_open_feature_fails_closed(db):
    db.query(FeatureCreditPrice).filter_by(feature_key=TUTOR_IMAGE_READ).delete()
    db.commit()
    svc = EntitlementService(db)
    with pytest.raises(APIError) as e:
        svc.check("u1", TUTOR_IMAGE_READ)
    assert e.value.status_code == 402
    assert e.value.code == "PLAN_REQUIRED"
    assert e.value.details["unpriced"] is True
    assert e.value.message == "«خواندن تصویر» فعلاً در دسترس نیست."
    with pytest.raises(APIError) as e:
        svc.consume("u1", TUTOR_IMAGE_READ)
    assert e.value.details["unpriced"] is True
    assert _balance(db) == 70
    assert _daily(db, TUTOR_IMAGE_READ) == 0


def test_unpriced_daily_challenge_is_free(db):
    _no_free_bamboo(db)
    _set_free(db, limits={**_GATES, DAILY_CHALLENGE: {}})
    svc = EntitlementService(db)
    assert _balance(db) == 0
    svc.check("u1", DAILY_CHALLENGE)        # must not raise
    svc.consume("u1", DAILY_CHALLENGE)      # nor this
    assert _daily(db, DAILY_CHALLENGE) == 1


def test_unpriced_final_exam_open_is_free_for_a_plan_that_gates_it(db):
    """«پیگیر» / «قهرمان» open exams without a bamboo price; «شروع» lacks the gate."""
    _no_free_bamboo(db)
    _subscribe(db, {**_GATES, FINAL_EXAM_OPEN: {}}, period_credits=400)
    svc = EntitlementService(db)
    assert _balance(db) == 0
    svc.check("u1", FINAL_EXAM_OPEN)        # must not raise
    svc.consume("u1", FINAL_EXAM_OPEN)      # nor this, and nothing is spent
    assert _balance(db) == 0


def test_plan_without_final_exam_gate_is_refused(db):
    _no_free_bamboo(db)
    _subscribe(db, dict(_GATES), period_credits=150)
    with pytest.raises(APIError) as exc:
        EntitlementService(db).check("u1", FINAL_EXAM_OPEN)
    assert exc.value.code == "PLAN_REQUIRED"


def test_out_of_bamboo_is_quota_exceeded_scope_credits(db):
    _no_free_bamboo(db)
    svc = EntitlementService(db)
    with pytest.raises(APIError) as e:
        svc.check("u1", TUTOR_MESSAGE)
    err = e.value
    assert err.status_code == 402
    assert err.code == "QUOTA_EXCEEDED"
    assert err.details["scope"] == "credits"
    assert err.details["credit_price"] == 1
    assert err.details["credit_balance"] == 0
    assert "resets_at" not in err.details
    assert err.message == ("بامبوی کافی برای «گفتگو با پاندرابات» نداری؛ ۱ بامبو لازم است. "
                           "شارژ کن یا پلن بالاتر بگیر.")
    with pytest.raises(APIError) as e:
        svc.consume("u1", TUTOR_MESSAGE)
    assert e.value.details["scope"] == "credits"
    assert _daily(db) == 0                   # the counter was restored


def test_cap_is_a_ceiling_not_an_allowance(db):
    _set_free(db, limits={**_GATES, TUTOR_MESSAGE: {"daily": 1}})
    svc = EntitlementService(db)
    svc.consume("u1", TUTOR_MESSAGE)
    assert _balance(db) == 69
    with pytest.raises(APIError) as e:
        svc.consume("u1", TUTOR_MESSAGE)
    assert e.value.code == "QUOTA_EXCEEDED"
    assert e.value.details["scope"] == "daily"
    with pytest.raises(APIError) as e:
        svc.check("u1", TUTOR_MESSAGE)
    assert e.value.details["scope"] == "daily"
    assert _balance(db) == 69
    assert _daily(db) == 1


def test_subscriber_spends_plan_bamboo(db):
    sub = _subscribe(db, dict(_GATES), period_credits=150)
    plan_lot = _lot(db, "plan", 150, f"plan:{sub.id}:1", expires_at=sub.ends_at,
                    subscription_id=sub.id)
    EntitlementService(db).consume("u1", TUTOR_MESSAGE)
    db.refresh(plan_lot)
    assert plan_lot.remaining == 149
    # A bamboo subscriber gets no free monthly top-up.
    assert db.query(CreditLot).filter_by(source="free_monthly").count() == 0


def test_legacy_subscriber_unchanged_while_free_plan_is_bamboo(db):
    _subscribe(db, {TUTOR_MESSAGE: {"daily": 1}}, period_credits=None)
    purchase = _lot(db, "purchase", 100, "purchase:p1")
    svc = EntitlementService(db)
    svc.consume("u1", TUTOR_MESSAGE)
    with pytest.raises(APIError) as e:
        svc.consume("u1", TUTOR_MESSAGE)
    assert e.value.code == "QUOTA_EXCEEDED"
    assert e.value.details["scope"] == "daily"
    assert "credit_price" not in e.value.details     # a subscriber is offered no bamboo
    db.refresh(purchase)
    assert purchase.remaining == 100


def test_legacy_free_plan_still_quota_then_bamboo(db):
    _set_free(db, welcome_credits=None, period_credits=None,
              limits={TUTOR_MESSAGE: {"daily": 1, "monthly": 10}})
    purchase = _lot(db, "purchase", 5, "purchase:p1")
    svc = EntitlementService(db)
    svc.consume("u1", TUTOR_MESSAGE)          # the free quota pays
    db.refresh(purchase)
    assert purchase.remaining == 5
    svc.consume("u1", TUTOR_MESSAGE)          # quota spent: bamboo pays
    db.refresh(purchase)
    assert purchase.remaining == 4
    assert db.query(CreditLot).filter(CreditLot.source.in_(["welcome", "free_monthly"])).count() == 0


def test_refund_restores_bamboo_and_counter(db):
    svc = EntitlementService(db)
    day = windows.tehran_today()
    svc.consume("u1", TUTOR_MESSAGE, ref="r1")
    svc.consume("u1", TUTOR_MESSAGE, ref="r2")
    assert (_balance(db), _daily(db)) == (68, 2)
    svc.refund("u1", TUTOR_MESSAGE, day=day, ref="r1")
    assert (_balance(db), _daily(db)) == (69, 1)
    svc.refund("u1", TUTOR_MESSAGE, day=day, ref="r1")     # again: nothing more
    assert (_balance(db), _daily(db)) == (69, 1)
    svc.refund("u1", TUTOR_MESSAGE, day=day)               # no ref: counter only
    assert (_balance(db), _daily(db)) == (69, 0)


def test_snapshot_bamboo_shape(db):
    _set_free(db, limits={**_GATES, TUTOR_MESSAGE: {"daily": 5}})
    snap = EntitlementService(db).snapshot("u1")
    credits = snap["credits"]
    assert credits["balance"] == 70
    assert credits["plan"] is None
    assert credits["free"] == 70
    assert credits["purchased"] == 0
    plan = snap["plan"]
    assert plan["key"] == "free"
    assert plan["period_credits"] == 20
    assert plan["next_top_up_at"] == windows.next_monthly_reset().isoformat()
    features = snap["features"]
    assert features[TUTOR_MESSAGE] == {
        "locked": False, "label_fa": "گفتگو با پاندرابات", "credit_price": 1,
        "daily": {"limit": 5, "used": 0}, "monthly": {"limit": None, "used": 0}}
    assert features[TUTOR_IMAGE_READ] == {
        "locked": False, "label_fa": "خواندن تصویر", "credit_price": 2}
    assert features[ADAPTIVE_GENERATE] == {
        "locked": True, "label_fa": "یادگیری تطبیقی", "credit_price": 3}


def test_snapshot_bamboo_subscriber(db):
    sub = _subscribe(db, dict(_GATES), period_credits=150)
    _lot(db, "plan", 150, f"plan:{sub.id}:1", expires_at=sub.ends_at, subscription_id=sub.id)
    snap = EntitlementService(db).snapshot("u1")
    assert snap["plan"]["key"] == "pro"
    assert snap["plan"]["period_credits"] == 150
    assert "next_top_up_at" not in snap["plan"]
    assert snap["credits"]["plan"]["amount"] == 150
    assert snap["features"][TUTOR_MESSAGE]["credit_price"] == 1   # subscribers spend bamboo too
