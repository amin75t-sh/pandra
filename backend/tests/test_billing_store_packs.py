#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo packs bought inside the Android app (Myket and Bazaar), verified by
the server before the app consumes them."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import (
    CreditLedgerEntry, CreditPack, Payment, Plan, Subscription)
from backend.app.services.billing import gateways
from backend.app.services.billing.gateways import Verdict

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)
client = TestClient(app)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


class _FakeStore:
    def __init__(self):
        self.verdicts: dict[str, Verdict] = {}

    def paid(self, token):
        self.verdicts[token] = Verdict(status="paid", raw={"purchaseState": 0})

    def verify_receipt(self, payment, purchase_token, product_id):
        return self.verdicts.get(purchase_token, Verdict(status="failed", reason="not_found"))


@pytest.fixture
def store(monkeypatch):
    fake = _FakeStore()
    monkeypatch.setattr(gateways, "get_store_gateway", lambda name: fake)
    return fake


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    for key, value in (("MYKET_ACCESS_TOKEN", "m"), ("MYKET_RSA_PUBLIC_KEY", ""),
                       ("MYKET_PACKAGE_NAME", "ir.pandra.bot"),
                       ("BAZAAR_API_SECRET", "b"), ("BAZAAR_RSA_PUBLIC_KEY", ""),
                       ("BAZAAR_PACKAGE_NAME", "ir.pandra.bot")):
        monkeypatch.setattr(settings, key, value)
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True, limits={}))
    db.add(CreditPack(id="b50", key="bamboo-50", title_fa="۵۰ بامبو", credits=50,
                      price_rials=200_000,
                      gateway_skus={"myket": "bamboo_50", "bazaar": "bamboo_50"}))
    db.add(CreditPack(id="web", key="bamboo-web", title_fa="فقط وب", credits=5,
                      price_rials=1, gateway_skus={}))
    db.commit()
    db.close()
    yield


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _checkout(auth, channel="myket", pack="b50"):
    return client.post("/api/app/billing/checkout",
                       json={"credit_pack_id": pack, "channel": channel}, headers=auth)


def _verify(channel, order, token="tok-1", product="bamboo_50"):
    return client.post(f"/api/app/billing/{channel}/verify", json={
        "order": order, "product_id": product, "purchase_token": token,
        "payload": order, "package_name": "ir.pandra.bot"})


def _balance(auth) -> int:
    return client.get("/api/app/billing/me", headers=auth).json()["credits"]["balance"]


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_a_store_lists_only_packs_it_sells(channel):
    packs = client.get(f"/api/app/billing/plans?channel={channel}",
                       headers=_auth()).json()["credit_packs"]
    assert [p["id"] for p in packs] == ["b50"]


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_checkout_hands_back_the_apps_purchase_link(channel):
    res = _checkout(_auth(), channel)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["redirect_url"] == f"pandra://purchase?sku=bamboo_50&order={body['payment_id']}"


def test_a_repeated_checkout_reuses_the_open_order():
    auth = _auth()
    assert _checkout(auth).json()["payment_id"] == _checkout(auth).json()["payment_id"]


def test_a_pack_without_a_sku_for_this_store_cannot_be_bought_there():
    assert _checkout(_auth(), "myket", "web").status_code == 400


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_a_verified_pack_credits_bamboo_and_no_subscription(store, channel):
    auth = _auth()
    order = _checkout(auth, channel).json()["payment_id"]
    store.paid("tok-1")
    assert _verify(channel, order).status_code == 200
    assert _balance(auth) == 50
    db = _Session()
    try:
        assert db.query(Subscription).count() == 0
        assert db.get(Payment, order).status == "paid"
    finally:
        db.close()


def test_re_verifying_the_same_purchase_credits_it_once(store):
    auth = _auth()
    order = _checkout(auth).json()["payment_id"]
    store.paid("tok-1")
    assert _verify("myket", order).status_code == 200
    assert _verify("myket", order).status_code == 200
    assert _balance(auth) == 50


def test_the_same_token_on_a_second_order_of_the_same_learner_credits_once(store):
    auth = _auth()
    first = _checkout(auth).json()["payment_id"]
    store.paid("tok-1")
    _verify("myket", first)
    db = _Session()
    db.get(Payment, first).created_at = db.get(Payment, first).created_at.replace(year=2000)
    db.commit()
    db.close()
    second = _checkout(auth).json()["payment_id"]
    assert second != first
    assert _verify("myket", second).status_code == 200
    assert _balance(auth) == 50
    db = _Session()
    try:
        assert db.query(CreditLedgerEntry).filter_by(kind="purchase").count() == 1
    finally:
        db.close()


def test_one_purchase_token_cannot_credit_two_accounts(store):
    a, b = _auth("09120000001"), _auth("09120000002")
    store.paid("tok-1")
    _verify("myket", _checkout(a).json()["payment_id"])
    res = _verify("myket", _checkout(b).json()["payment_id"])
    assert res.status_code == 409
    assert _balance(b) == 0


def test_a_receipt_for_another_product_is_refused(store):
    order = _checkout(_auth()).json()["payment_id"]
    store.paid("tok-1")
    assert _verify("myket", order, product="1month").status_code == 400
    assert _verify("myket", order, product="bamboo_10").status_code == 400


def test_a_purchase_the_store_does_not_vouch_for_credits_nothing(store):
    auth = _auth()
    order = _checkout(auth).json()["payment_id"]
    res = _verify("myket", order, token="unknown")
    assert res.status_code == 422
    assert _balance(auth) == 0
