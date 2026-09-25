#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bazaar subscriptions: checkout hands out the app's purchase link, and the
app's receipt becomes a subscription only once Bazaar vouches for it.

The adapter half runs against Bazaar's *documented* responses through an
injected HTTP call; the live API was not reachable when this was written.
"""
import base64
import json
from datetime import datetime, timedelta, timezone
from urllib.error import URLError

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import Payment, Plan, Subscription
from backend.app.services.billing import gateways
from backend.app.services.billing.gateways import BazaarGateway, Verdict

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
SKU = "sub_monthly"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


class _FakeStore:
    """Answers verify_receipt the way BazaarGateway would, per purchase token."""
    name = "bazaar"

    def __init__(self):
        self.verdicts: dict[str, Verdict] = {}
        self.calls: list[tuple[str, str]] = []

    def active(self, token, *, linked="linked-1", days=30):
        until = _now() + timedelta(days=days)
        self.verdicts[token] = Verdict(status="paid", gateway_ref=linked,
                                       valid_until=until, raw={"sku": SKU})
        return until

    def verify_receipt(self, payment, purchase_token, product_id):
        self.calls.append((purchase_token, product_id))
        return self.verdicts.get(purchase_token,
                                 Verdict(status="failed", reason="not_found"))


@pytest.fixture
def store(monkeypatch):
    fake = _FakeStore()
    monkeypatch.setattr(gateways, "get_store_gateway", lambda name: fake)
    return fake


@pytest.fixture(autouse=True)
def _reset():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    original = (settings.BAZAAR_API_SECRET, settings.BAZAAR_RSA_PUBLIC_KEY)
    settings.BAZAAR_API_SECRET = "pishkhan-secret"
    settings.BAZAAR_RSA_PUBLIC_KEY = ""
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True, limits={}))
    db.add(Plan(id="pro1", key="pro-1m", title_fa="حرفه‌ای", price_rials=500_000,
                duration_days=30, limits={"tutor.message": {"daily": 100}},
                gateway_skus={"bazaar": SKU}))
    db.add(Plan(id="web1", key="web-only", title_fa="فقط وب", price_rials=1,
                duration_days=30, limits={}))
    db.commit()
    db.close()
    yield
    settings.BAZAAR_API_SECRET, settings.BAZAAR_RSA_PUBLIC_KEY = original


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _checkout(auth, plan_id="pro1") -> str:
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": plan_id, "channel": "bazaar"}, headers=auth)
    assert res.status_code == 200, res.text
    return res.json()["payment_id"]


def _verify(order, token="tok-1", product_id=SKU, **extra):
    return client.post("/api/app/billing/bazaar/verify", json={
        "order": order, "product_id": product_id, "purchase_token": token, **extra})


def _payment(pid) -> Payment:
    db = _Session()
    try:
        return db.get(Payment, pid)
    finally:
        db.close()


def _subscriptions() -> list[Subscription]:
    db = _Session()
    try:
        return db.query(Subscription).all()
    finally:
        db.close()


# ---- checkout ---------------------------------------------------------------
def test_checkout_hands_back_the_apps_purchase_link():
    auth = _auth()
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "bazaar"}, headers=auth)
    body = res.json()
    assert body["redirect_url"] == f"pandra://purchase?sku={SKU}&order={body['payment_id']}"
    payment = _payment(body["payment_id"])
    assert (payment.gateway, payment.channel, payment.status) == ("bazaar", "bazaar", "pending")
    assert payment.gateway_ref is None


def test_the_bazaar_channel_stays_closed_until_the_server_can_verify():
    settings.BAZAAR_API_SECRET = ""
    auth = _auth()
    assert client.get("/api/app/billing/plans?channel=bazaar",
                      headers=auth).json()["gateways"] == []
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "bazaar"}, headers=auth)
    assert res.status_code == 400


def test_a_plan_with_no_bazaar_sku_cannot_be_bought_in_bazaar():
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "web1", "channel": "bazaar"}, headers=_auth())
    assert res.status_code == 400


def test_the_app_is_only_shown_plans_bazaar_sells():
    auth = _auth()
    def keys(channel):
        res = client.get(f"/api/app/billing/plans?channel={channel}", headers=auth)
        return {p["key"] for p in res.json()["plans"]}
    assert keys("bazaar") == {"pro-1m"}
    assert keys("myket") == set()
    assert keys("web") == {"pro-1m", "web-only"}


# ---- verify -----------------------------------------------------------------
def test_a_confirmed_purchase_becomes_a_subscription_on_bazaars_clock(store):
    auth = _auth()
    order = _checkout(auth)
    until = store.active("tok-1")

    res = _verify(order)
    assert res.status_code == 200, res.text
    payment = _payment(order)
    assert (payment.status, payment.gateway_ref) == ("paid", "linked-1")
    [sub] = _subscriptions()
    # Bazaar's validUntil, not now + duration_days.
    assert sub.ends_at == until and sub.plan_key_snapshot == "pro-1m"
    me = client.get("/api/app/billing/me", headers=auth).json()
    assert me["plan"]["key"] == "pro-1m"


def test_re_verifying_the_same_purchase_credits_it_once(store):
    order = _checkout(_auth())
    until = store.active("tok-1")
    _verify(order)
    assert _verify(order).status_code == 200
    [sub] = _subscriptions()
    assert sub.ends_at == until


def test_a_renewal_bazaar_reports_moves_the_end_date_forward(store):
    """The app re-sends an owned subscription; after Bazaar charges the next
    period its validUntil is later, and that is what the learner gets."""
    order = _checkout(_auth())
    store.active("tok-1", days=30)
    _verify(order)
    later = store.active("tok-1", days=60)
    _verify(order)
    [sub] = _subscriptions()
    assert sub.ends_at == later


def test_buying_again_while_subscribed_is_answered_without_a_second_credit(store):
    auth = _auth()
    first = _checkout(auth)
    store.active("tok-1")
    _verify(first)

    second = _checkout(auth)
    res = _verify(second)
    assert res.status_code == 200
    assert len(_subscriptions()) == 1
    assert _payment(second).status == "pending"
    assert _payment(second).raw == {"already_credited_by": first}


def test_one_bazaar_subscription_cannot_pay_for_two_accounts(store):
    store.active("tok-1")
    _verify(_checkout(_auth("09120000001")))
    res = _verify(_checkout(_auth("09120000002")))
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "SUBSCRIPTION_OWNED_BY_ANOTHER_ACCOUNT"
    assert len(_subscriptions()) == 1


def test_a_purchase_bazaar_does_not_vouch_for_is_refused(store):
    order = _checkout(_auth())
    store.verdicts["tok-1"] = Verdict(status="failed", reason="expired")
    res = _verify(order)
    assert res.status_code == 422
    assert res.json()["error"]["details"]["reason"] == "expired"
    assert _payment(order).status == "failed" and _subscriptions() == []


def test_when_bazaar_cannot_answer_nothing_is_written_off(store):
    """The learner may have paid; the app retries, so the order stays open."""
    order = _checkout(_auth())
    store.verdicts["tok-1"] = Verdict(status="pending", reason="unreachable")
    res = _verify(order)
    assert res.status_code == 503
    assert _payment(order).status == "pending"


def test_a_receipt_for_another_product_is_refused_before_asking_bazaar(store):
    order = _checkout(_auth())
    res = _verify(order, product_id="cheaper_sku")
    assert res.status_code == 400 and store.calls == []


def test_an_unknown_order_is_404(store):
    assert _verify("no-such-order").status_code == 404


# ---- signed receipts (BAZAAR_RSA_PUBLIC_KEY) ---------------------------------
@pytest.fixture
def signing_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    settings.BAZAAR_RSA_PUBLIC_KEY = base64.b64encode(public).decode()
    return key


def _signed(key, **fields):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    original = json.dumps({"packageName": settings.BAZAAR_PACKAGE_NAME,
                           "productId": SKU, "purchaseToken": "tok-1", **fields})
    signature = key.sign(original.encode(), padding.PKCS1v15(), hashes.SHA1())
    return {"original_json": original,
            "data_signature": base64.b64encode(signature).decode()}


def test_a_signed_receipt_for_this_order_is_accepted(store, signing_key):
    order = _checkout(_auth())
    store.active("tok-1")
    res = _verify(order, **_signed(signing_key, developerPayload=order))
    assert res.status_code == 200, res.text


def test_a_receipt_started_by_someone_else_is_refused(store, signing_key):
    """A token lifted from another learner's phone carries their order as the
    signed payload — which is exactly what gives it away."""
    victims_order = _checkout(_auth("09120000001"))
    thiefs_order = _checkout(_auth("09120000002"))
    store.active("tok-1")
    res = _verify(thiefs_order, **_signed(signing_key, developerPayload=victims_order))
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "RECEIPT_INVALID"


def test_a_tampered_receipt_is_refused(store, signing_key):
    order = _checkout(_auth())
    store.active("tok-1")
    receipt = _signed(signing_key, developerPayload=order)
    receipt["original_json"] = receipt["original_json"].replace("tok-1", "tok-2")
    assert _verify(order, token="tok-2", **receipt).status_code == 422


def test_with_the_key_configured_an_unsigned_receipt_is_refused(store, signing_key):
    order = _checkout(_auth())
    store.active("tok-1")
    assert _verify(order).status_code == 422


# ---- the adapter, against Bazaar's documented responses ---------------------
def _gateway(status, body, *, now=None):
    seen = {}

    def http_get(url, headers, timeout):
        seen.update(url=url, headers=headers)
        if isinstance(body, Exception):
            raise body
        return status, body
    gw = BazaarGateway("ir.pandra.bot", "secret", http_get=http_get,
                       now=now or (lambda: datetime(2026, 1, 1)))
    return gw, seen


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def test_adapter_asks_the_active_subscriptions_endpoint_with_the_pishkhan_header():
    gw, seen = _gateway(404, {"error": "not_found"})
    gw.verify_receipt(Payment(id="p"), "tok/1", SKU)
    assert seen["url"] == ("https://pardakht.cafebazaar.ir/devapi/v2/api/applications/"
                           "ir.pandra.bot/active-subscriptions/tok%2F1/")
    assert seen["headers"] == {"CAFEBAZAAR-PISHKHAN-API-SECRET": "secret"}


def test_adapter_active_subscription_is_paid_until_bazaars_date():
    until = datetime(2026, 2, 1)
    gw, _ = _gateway(200, {"subscriptions": [{
        "sku": SKU, "validUntilTimestampMsec": _ms(until),
        "linkedSubscriptionToken": "linked-9", "autoRenewing": True}]})
    verdict = gw.verify_receipt(Payment(id="p"), "tok", SKU)
    assert (verdict.status, verdict.gateway_ref, verdict.valid_until) == \
        ("paid", "linked-9", until)


def test_adapter_a_200_for_an_ended_subscription_is_not_a_purchase():
    """Bazaar's own warning: success is not proof, compare validUntil."""
    gw, _ = _gateway(200, {"subscriptions": [{
        "sku": SKU, "validUntilTimestampMsec": _ms(datetime(2025, 12, 1))}]})
    verdict = gw.verify_receipt(Payment(id="p"), "tok", SKU)
    assert (verdict.status, verdict.reason) == ("failed", "expired")


def test_adapter_an_active_subscription_to_another_product_does_not_count():
    gw, _ = _gateway(200, {"subscriptions": [{
        "sku": "other", "validUntilTimestampMsec": _ms(datetime(2026, 2, 1))}]})
    assert gw.verify_receipt(Payment(id="p"), "tok", SKU).reason == "wrong_product"


def test_adapter_only_not_found_means_not_purchased():
    gw, _ = _gateway(404, {"error": "not_found"})
    assert gw.verify_receipt(Payment(id="p"), "tok", SKU).status == "failed"
    # A wrong package name or secret is our misconfiguration, not a refusal.
    for status, body in ((404, {"error": "invalid_value"}), (401, {}), (500, {})):
        gw, _ = _gateway(status, body)
        assert gw.verify_receipt(Payment(id="p"), "tok", SKU).status == "pending"


def test_adapter_unreachable_bazaar_is_pending():
    gw, _ = _gateway(0, URLError("no route"))
    assert gw.verify_receipt(Payment(id="p"), "tok", SKU).status == "pending"
