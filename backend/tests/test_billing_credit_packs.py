#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Buying bamboo end to end, against the mock gateway."""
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
from backend.app.models.billing import (
    CreditLedgerEntry, CreditPack, Payment, Plan, Subscription)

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


client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "PAYMENT_GATEWAY", "mock")
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
                limits={"tutor.message": {"daily": 2, "monthly": 10}}))
    db.add(CreditPack(id="b50", key="bamboo-50", title_fa="۵۰ بامبو", credits=50,
                      price_rials=200_000, sort_order=1))
    db.add(CreditPack(id="b10", key="bamboo-10", title_fa="۱۰ بامبو", credits=10,
                      price_rials=50_000, sort_order=0))
    db.add(CreditPack(id="old", key="bamboo-old", title_fa="قدیمی", credits=5,
                      price_rials=1, is_archived=True))
    db.commit()
    db.close()
    yield


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _checkout(auth, pack_id="b50"):
    return client.post("/api/app/billing/checkout",
                       json={"credit_pack_id": pack_id, "channel": "web"}, headers=auth)


def _ref() -> str:
    db = _Session()
    try:
        return db.query(Payment).order_by(Payment.created_at.desc()).first().gateway_ref
    finally:
        db.close()


def _callback(ref, **params):
    return client.get("/api/app/billing/callback/mock",
                      params={"result": "ok", "ref": ref, **params}, follow_redirects=False)


def _balance(auth) -> int:
    return client.get("/api/app/billing/me", headers=auth).json()["credits"]["balance"]


def test_plans_lists_live_packs_in_order_on_the_web():
    packs = client.get("/api/app/billing/plans?channel=web", headers=_auth()).json()["credit_packs"]
    assert [p["id"] for p in packs] == ["b10", "b50"]
    assert packs[1] == {"id": "b50", "key": "bamboo-50", "title_fa": "۵۰ بامبو",
                        "credits": 50, "price_rials": 200_000}


def test_a_store_channel_sells_no_bamboo_in_phase_one():
    for channel in ("bazaar", "myket"):
        body = client.get(f"/api/app/billing/plans?channel={channel}", headers=_auth()).json()
        assert body["credit_packs"] == []


def test_buying_a_pack_credits_bamboo_and_no_subscription():
    auth = _auth()
    assert _checkout(auth).status_code == 200
    res = _callback(_ref())
    assert res.status_code == 303
    assert res.headers["location"].endswith("/app/plans/callback?status=paid&credits=50")
    assert _balance(auth) == 50
    me = client.get("/api/app/billing/me", headers=auth).json()
    assert me["plan"]["key"] == "free"
    db = _Session()
    try:
        assert db.query(Subscription).count() == 0
        payment = db.query(Payment).one()
        assert (payment.status, payment.plan_id, payment.credits) == ("paid", None, 50)
    finally:
        db.close()


def test_a_replayed_callback_credits_once():
    auth = _auth()
    _checkout(auth)
    ref = _ref()
    _callback(ref)
    _callback(ref)
    assert _balance(auth) == 50
    db = _Session()
    try:
        assert db.query(CreditLedgerEntry).filter_by(kind="purchase").count() == 1
    finally:
        db.close()


def test_a_cancelled_payment_credits_nothing():
    auth = _auth()
    _checkout(auth)
    res = client.get("/api/app/billing/callback/mock",
                     params={"result": "cancel", "ref": _ref()}, follow_redirects=False)
    assert res.headers["location"].endswith("status=failed")
    assert _balance(auth) == 0


def test_a_wrong_amount_credits_nothing():
    auth = _auth()
    _checkout(auth)
    _callback(_ref(), amount=1)
    assert _balance(auth) == 0


def test_editing_the_pack_after_checkout_does_not_change_the_order():
    auth = _auth()
    _checkout(auth)
    db = _Session()
    db.get(CreditPack, "b50").credits = 999
    db.commit()
    db.close()
    _callback(_ref())
    assert _balance(auth) == 50


def test_checkout_needs_exactly_one_of_plan_and_pack():
    auth = _auth()
    both = client.post("/api/app/billing/checkout",
                       json={"plan_id": "free1", "credit_pack_id": "b50"}, headers=auth)
    neither = client.post("/api/app/billing/checkout", json={"channel": "web"}, headers=auth)
    assert both.status_code == 400
    assert neither.status_code == 400


def test_an_archived_or_unknown_pack_is_not_for_sale():
    auth = _auth()
    assert _checkout(auth, "old").status_code == 404
    assert _checkout(auth, "nope").status_code == 404


def test_a_store_channel_cannot_check_out_a_pack(monkeypatch):
    monkeypatch.setattr(settings, "MYKET_ACCESS_TOKEN", "token")
    res = client.post("/api/app/billing/checkout",
                      json={"credit_pack_id": "b50", "channel": "myket"}, headers=_auth())
    assert res.status_code == 400
