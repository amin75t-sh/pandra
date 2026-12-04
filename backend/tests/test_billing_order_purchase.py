#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GET /api/app/billing/orders/{order}/purchase: the app asks the server what
an order buys instead of carrying a product list. Also the data-driven plan
SKU rule (`gateways.is_store_plan_sku`)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import CreditPack, Payment, Plan
from backend.app.services.billing import gateways
from backend.app.services.billing.gateways import Verdict
from datetime import datetime, timedelta, timezone

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)
client = TestClient(app)
GONE = {"error": {"code": "ORDER_NOT_FOUND"}}


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


class _FakeStore:
    def __init__(self):
        self.paid_tokens: set[str] = set()

    def paid(self, token):
        self.paid_tokens.add(token)

    def verify_receipt(self, payment, purchase_token, product_id):
        if purchase_token not in self.paid_tokens:
            return Verdict(status="failed", reason="not_found")
        until = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30)
        return Verdict(status="paid", gateway_ref="sub-" + purchase_token,
                       valid_until=until, raw={"purchaseState": 0})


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
    db.add(CreditPack(id="b20", key="bamboo-20", title_fa="۲۰ بامبو", credits=20,
                      price_rials=500_000,
                      gateway_skus={"myket": "bamboo20", "bazaar": "bamboo20"}))
    db.add(Plan(id="pro1", key="pro-1m", title_fa="حرفه‌ای", price_rials=500_000,
                duration_days=30, limits={},
                gateway_skus={"myket": "1month", "bazaar": "1month"}))
    db.add(Plan(id="half", key="pro-6m", title_fa="شش‌ماهه", price_rials=900_000,
                duration_days=180, limits={},
                gateway_skus={"myket": "6month", "bazaar": "6month"}))
    db.commit()
    db.close()
    yield


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _order(channel, *, pack=None, plan=None, auth=None) -> str:
    body = {"channel": channel}
    body.update({"credit_pack_id": pack} if pack else {"plan_id": plan})
    res = client.post("/api/app/billing/checkout", json=body, headers=auth or _auth())
    assert res.status_code == 200, res.text
    return res.json()["payment_id"]


def _purchase(order, store_name):
    return client.get(f"/api/app/billing/orders/{order}/purchase",
                      params={"store": store_name})


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_a_pack_order_is_a_consumable_bamboo_sku(channel):
    res = _purchase(_order(channel, pack="b20"), channel)
    assert res.status_code == 200, res.text
    assert res.json() == {"sku": "bamboo20", "consumable": True,
                          "price_rials": 500_000, "dynamic_price_token": None}


@pytest.mark.parametrize("channel,consumable", [("bazaar", False), ("myket", True)])
def test_a_plan_order_is_consumable_only_on_myket(channel, consumable):
    res = _purchase(_order(channel, plan="pro1"), channel)
    assert res.status_code == 200, res.text
    assert res.json() == {"sku": "1month", "consumable": consumable,
                          "price_rials": 500_000, "dynamic_price_token": None}


def test_no_authorization_header_is_needed():
    order = _order("myket", pack="b20")
    assert "Authorization" not in client.headers
    assert _purchase(order, "myket").status_code == 200


def _assert_gone(res):
    assert res.status_code == 404, res.text
    assert res.json()["error"]["code"] == "ORDER_NOT_FOUND"
    assert res.json()["error"]["message"] == "این سفارش پیدا نشد."


def test_the_wrong_store_is_not_found():
    _assert_gone(_purchase(_order("myket", pack="b20"), "bazaar"))


def test_an_unknown_store_is_not_found():
    order = _order("myket", pack="b20")
    _assert_gone(_purchase(order, "googleplay"))
    _assert_gone(_purchase(order, "zarinpal"))
    _assert_gone(client.get(f"/api/app/billing/orders/{order}/purchase"))


def test_an_unknown_order_is_not_found():
    _assert_gone(_purchase("00000000-0000-4000-8000-000000000000", "myket"))


def test_a_paid_order_is_conflict_so_a_lost_verify_response_is_recoverable(store):
    order = _order("myket", pack="b20")
    store.paid("tok-1")
    assert client.post("/api/app/billing/myket/verify", json={
        "order": order, "product_id": "bamboo20", "purchase_token": "tok-1",
        "payload": order, "package_name": "ir.pandra.bot"}).status_code == 200
    res = _purchase(order, "myket")
    assert res.status_code == 409, res.text
    assert res.json()["error"]["code"] == "ORDER_ALREADY_PAID"
    assert res.json()["error"]["message"] == "این خرید قبلاً ثبت شده است."
    # another store still learns nothing about it
    _assert_gone(_purchase(order, "bazaar"))


def test_responses_are_never_cached(store):
    order = _order("myket", pack="b20")
    ok = _purchase(order, "myket")
    gone = _purchase("00000000-0000-4000-8000-000000000000", "myket")
    store.paid("tok-1")
    client.post("/api/app/billing/myket/verify", json={
        "order": order, "product_id": "bamboo20", "purchase_token": "tok-1",
        "payload": order, "package_name": "ir.pandra.bot"})
    paid = _purchase(order, "myket")
    assert (ok.status_code, gone.status_code, paid.status_code) == (200, 404, 409)
    for res in (ok, gone, paid):
        assert res.headers["cache-control"] == "no-store"


def test_a_pack_whose_sku_was_removed_after_checkout_is_not_found():
    order = _order("myket", pack="b20")
    db = _Session()
    db.get(CreditPack, "b20").gateway_skus = {"bazaar": "bamboo20"}
    db.commit()
    db.close()
    _assert_gone(_purchase(order, "myket"))


def test_a_plan_whose_sku_became_invalid_after_checkout_is_not_found():
    order = _order("bazaar", plan="pro1")
    db = _Session()
    db.get(Plan, "pro1").gateway_skus = {"bazaar": "trial_subscription"}
    db.commit()
    db.close()
    _assert_gone(_purchase(order, "bazaar"))


# -- plan SKUs are data ------------------------------------------------------

@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_a_new_plan_sku_works_end_to_end_without_a_deploy(store, channel):
    auth = _auth()
    plans = client.get(f"/api/app/billing/plans?channel={channel}",
                       headers=auth).json()["plans"]
    assert "half" in [p["id"] for p in plans]
    order = _order(channel, plan="half", auth=auth)
    assert _purchase(order, channel).json()["sku"] == "6month"
    store.paid("tok-6")
    res = client.post(f"/api/app/billing/{channel}/verify", json={
        "order": order, "product_id": "6month", "purchase_token": "tok-6",
        "payload": order, "package_name": "ir.pandra.bot"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "paid"


@pytest.mark.parametrize("sku", ["1month", "6month", "pro_plan.v2", "a:b-c", "x" * 128])
def test_the_plan_sku_rule_accepts_the_apps_identifier_shape(sku):
    for store_name in ("myket", "bazaar"):
        assert gateways.is_store_plan_sku(store_name, sku)


@pytest.mark.parametrize("sku", [
    "trial_subscription", "bamboo20", "bamboo", "bamboo_x", "", "x" * 129, "has space", "bamboo۲۰",
    "tab\t", "new\n", "slash/x", None, 5, b"1month"])
def test_the_plan_sku_rule_refuses_everything_else(sku):
    for store_name in ("myket", "bazaar"):
        assert not gateways.is_store_plan_sku(store_name, sku)


def test_the_plan_sku_rule_needs_a_store():
    assert not gateways.is_store_plan_sku("zarinpal", "1month")
    assert not gateways.is_store_plan_sku(None, "1month")


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_trial_subscription_on_a_plan_is_neither_listed_nor_sold(channel):
    db = _Session()
    db.add(Plan(id="trial", key="trial", title_fa="آزمایشی", price_rials=1,
                duration_days=7, limits={}, gateway_skus={channel: "trial_subscription"}))
    db.commit()
    db.close()
    auth = _auth()
    plans = client.get(f"/api/app/billing/plans?channel={channel}",
                       headers=auth).json()["plans"]
    assert "trial" not in [p["id"] for p in plans]
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "trial", "channel": channel}, headers=auth)
    assert res.status_code == 400


# -- review fixes ------------------------------------------------------------

def _body(res):
    return res.json()


def test_every_refusal_is_the_identical_404_body(store):
    refusals = []
    refusals.append(_purchase("00000000-0000-4000-8000-000000000000", "myket"))
    refusals.append(_purchase(_order("myket", pack="b20"), "bazaar"))
    refusals.append(_purchase(_order("myket", pack="b20"), "nope"))
    # failed order
    failed = _order("myket", pack="b20")
    db = _Session()
    db.get(Payment, failed).status = "failed"
    db.commit()
    db.close()
    refusals.append(_purchase(failed, "myket"))
    # redirect-gateway payment queried as a store
    web = _order("web", plan="pro1")
    refusals.append(_purchase(web, "myket"))
    # malformed order ids
    for bad in ("a b", "x" * 129, "%00", "a%00b", "bad%20id"):
        refusals.append(client.get(f"/api/app/billing/orders/{bad}/purchase",
                                   params={"store": "myket"}))
    for res in refusals:
        assert res.status_code == 404, res.text
        assert _body(res) == _body(refusals[0])
    assert _body(refusals[0])["error"]["code"] == "ORDER_NOT_FOUND"


@pytest.mark.parametrize("sku", ["1month", "bamboo 20", "bamboo20\n", "bamboo" + "0" * 123])
def test_a_pack_sku_changed_to_something_unusable_is_not_found(sku):
    order = _order("myket", pack="b20")
    db = _Session()
    db.get(CreditPack, "b20").gateway_skus = {"myket": sku}
    db.commit()
    db.close()
    _assert_gone(_purchase(order, "myket"))
