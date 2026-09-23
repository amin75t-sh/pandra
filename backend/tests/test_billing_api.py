#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The purchase flow end to end, against the mock gateway."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.models.billing import Payment, Plan, Subscription

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)

PRO_LIMITS = {"tutor.message": {"daily": 100, "monthly": 2000},
              "tutor.image_read": {"daily": 20, "monthly": 300}}


@pytest.fixture(autouse=True)
def _reset():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    original = settings.PAYMENT_GATEWAY
    settings.PAYMENT_GATEWAY = "mock"
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
                limits={"tutor.message": {"daily": 2, "monthly": 10}}))
    db.add(Plan(id="pro1", key="pro-1m", title_fa="حرفه‌ای یک‌ماهه", is_free=False,
                price_rials=500_000, duration_days=30, limits=dict(PRO_LIMITS)))
    db.add(Plan(id="old1", key="retired", title_fa="بازنشسته", is_free=False,
                is_archived=True, price_rials=1, duration_days=30, limits={}))
    db.commit()
    db.close()
    yield
    settings.PAYMENT_GATEWAY = original


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _buy(auth) -> str:
    """Checkout then confirm; returns the gateway ref."""
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    assert res.status_code == 200, res.text
    db = _Session()
    # `.one()` would blow up the second time this helper runs — the renewal
    # test buys twice and each checkout leaves its own payment row behind.
    ref = (db.query(Payment).order_by(Payment.created_at.desc())
             .first().gateway_ref)
    db.close()
    client.get(f"/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)
    return ref


def test_plans_lists_purchasable_plans_only():
    body = client.get("/api/app/billing/plans", params={"channel": "web"},
                      headers=_auth()).json()
    keys = {p["key"] for p in body["plans"]}
    assert "pro-1m" in keys
    assert "retired" not in keys      # archived
    assert "free" not in keys         # not purchasable
    assert body["gateways"] == ["mock"]


def test_store_channel_is_offered_no_gateway_this_round():
    body = client.get("/api/app/billing/plans", params={"channel": "bazaar"},
                      headers=_auth()).json()
    assert body["gateways"] == []


def test_checkout_returns_a_redirect_url_and_a_pending_payment():
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "web"}, headers=_auth())
    assert res.status_code == 200
    assert res.json()["redirect_url"]
    db = _Session()
    pay = db.query(Payment).one()
    assert pay.status == "pending"
    assert pay.amount_rials == 500_000      # snapshotted from the plan
    db.close()


def test_a_confirmed_callback_activates_a_subscription_with_snapshots():
    auth = _auth()
    _buy(auth)
    db = _Session()
    sub = db.query(Subscription).one()
    assert sub.status == "active"
    assert sub.plan_key_snapshot == "pro-1m"
    assert sub.price_rials_snapshot == 500_000
    assert sub.limits_snapshot == PRO_LIMITS
    assert db.query(Payment).one().status == "paid"
    db.close()


def test_replaying_the_callback_does_not_buy_a_second_month():
    """The PSP retries and the learner refreshes; both land here."""
    auth = _auth()
    ref = _buy(auth)
    db = _Session()
    first_end = db.query(Subscription).one().ends_at
    db.close()

    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)

    db = _Session()
    assert db.query(Subscription).count() == 1
    assert db.query(Subscription).one().ends_at == first_end
    db.close()


def test_a_cancelled_payment_activates_nothing():
    auth = _auth()
    client.post("/api/app/billing/checkout",
                json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()
    client.get("/api/app/billing/callback/mock",
               params={"result": "cancel", "ref": ref}, follow_redirects=False)
    db = _Session()
    assert db.query(Subscription).count() == 0
    assert db.query(Payment).one().status == "failed"
    db.close()


def test_an_amount_mismatch_fails_rather_than_activating():
    auth = _auth()
    client.post("/api/app/billing/checkout",
                json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()
    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref, "amount": 1},
               follow_redirects=False)
    db = _Session()
    assert db.query(Subscription).count() == 0
    db.close()


def test_a_gateway_reported_amount_mismatch_fails_at_the_service_level(monkeypatch):
    """The test above drives MockGateway.verify(), which already rejects a
    mismatched amount before BillingService ever sees it (`reported !=
    payment.amount_rials` inside verify() itself) — so it cannot tell whether
    the service's OWN `verdict.amount_rials != payment.amount_rials` guard in
    handle_callback() is what's doing the work, or whether it could be
    deleted without either test noticing. This drives a gateway whose
    verify() reports "paid" with the wrong amount, so BillingService's guard
    is what has to catch it.
    """
    from backend.app.services.billing import gateways as gateways_module
    from backend.app.services.billing.gateways import Verdict

    auth = _auth()
    client.post("/api/app/billing/checkout",
                json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()

    class _WrongAmountGateway:
        name = "mock"

        def verify(self, payment, params):
            return Verdict(status="paid", amount_rials=1,
                           gateway_ref=ref, raw=dict(params))

    monkeypatch.setattr(gateways_module, "get_redirect_gateway",
                        lambda name: _WrongAmountGateway())
    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)
    db = _Session()
    assert db.query(Subscription).count() == 0
    assert db.query(Payment).one().status == "failed"
    db.close()


def test_buying_again_while_active_extends_rather_than_duplicating():
    auth = _auth()
    _buy(auth)
    db = _Session()
    first_end = db.query(Subscription).one().ends_at
    db.close()
    _buy(auth)
    db = _Session()
    actives = db.query(Subscription).filter_by(status="active").all()
    assert len(actives) == 1
    assert actives[0].ends_at > first_end
    db.close()


def test_checkout_refuses_an_archived_plan():
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "old1", "channel": "web"}, headers=_auth())
    assert res.status_code == 400


def test_me_reports_the_free_plan_before_any_purchase():
    body = client.get("/api/app/billing/me", headers=_auth()).json()
    assert body["plan"]["key"] == "free"
    assert body["features"]["tutor.image_read"]["locked"] is True


def test_me_reports_the_paid_plan_and_unlocks_after_purchase():
    auth = _auth()
    _buy(auth)
    body = client.get("/api/app/billing/me", headers=auth).json()
    assert body["plan"]["key"] == "pro-1m"
    assert body["plan"]["ends_at"]
    assert body["features"]["tutor.image_read"]["locked"] is False
    assert body["features"]["tutor.message"]["daily"]["limit"] == 100
