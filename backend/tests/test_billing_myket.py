#!/usr/bin/env python3
"""Myket consumable plans: server verification precedes app consumption."""
import base64
import json
from datetime import datetime, timedelta, timezone
from urllib.error import URLError

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import Payment, Plan, Subscription
from backend.app.services.billing import gateways
from backend.app.services.billing.gateways import MyketGateway, Verdict

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

SKU = "1month"


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


class _FakeMyket:
    name = "myket"

    def __init__(self):
        self.verdicts: dict[str, Verdict] = {}
        self.calls: list[tuple[str, str]] = []

    def paid(self, token: str):
        self.verdicts[token] = Verdict(status="paid", raw={"purchaseState": 0})

    def verify_receipt(self, payment, purchase_token, product_id):
        self.calls.append((purchase_token, product_id))
        return self.verdicts.get(
            purchase_token, Verdict(status="failed", reason="not_found"))


@pytest.fixture
def store(monkeypatch):
    fake = _FakeMyket()
    monkeypatch.setattr(gateways, "get_store_gateway", lambda name: fake)
    return fake


@pytest.fixture(autouse=True)
def _reset():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    original = (settings.MYKET_ACCESS_TOKEN, settings.MYKET_RSA_PUBLIC_KEY,
                settings.MYKET_PACKAGE_NAME)
    settings.MYKET_ACCESS_TOKEN = "access-secret"
    settings.MYKET_RSA_PUBLIC_KEY = ""
    settings.MYKET_PACKAGE_NAME = "ir.pandra.bot"
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True, limits={}))
    db.add(Plan(id="pro1", key="pro-1m", title_fa="حرفه‌ای", price_rials=500_000,
                duration_days=30, limits={"tutor.message": {"daily": 100}},
                gateway_skus={"myket": SKU}))
    db.commit()
    db.close()
    yield
    (settings.MYKET_ACCESS_TOKEN, settings.MYKET_RSA_PUBLIC_KEY,
     settings.MYKET_PACKAGE_NAME) = original


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _checkout(auth) -> str:
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "myket"}, headers=auth)
    assert res.status_code == 200, res.text
    assert res.json()["redirect_url"].startswith(
        f"pandra://purchase?sku={SKU}&order=")
    return res.json()["payment_id"]


def _verify(order, token="tok-1", **extra):
    body = {"order": order, "product_id": SKU, "purchase_token": token,
            "payload": order, "package_name": "ir.pandra.bot", **extra}
    return client.post("/api/app/billing/myket/verify", json=body)


def _payment(payment_id: str) -> Payment:
    db = _Session()
    try:
        return db.get(Payment, payment_id)
    finally:
        db.close()


def _subscriptions() -> list[Subscription]:
    db = _Session()
    try:
        return db.query(Subscription).all()
    finally:
        db.close()


def test_myket_channel_is_closed_without_the_backend_access_token():
    settings.MYKET_ACCESS_TOKEN = ""
    auth = _auth()
    assert client.get("/api/app/billing/plans?channel=myket",
                      headers=auth).json()["gateways"] == []
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "myket"}, headers=auth)
    assert res.status_code == 400


def test_confirmed_consumable_credits_exactly_one_plan_duration(store):
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    order = _checkout(_auth())
    store.paid("tok-1")

    assert _verify(order).status_code == 200
    assert _verify(order).status_code == 200
    assert _payment(order).status == "paid"
    [subscription] = _subscriptions()
    assert before + timedelta(days=29) < subscription.ends_at < before + timedelta(days=31)


def test_a_second_purchase_on_a_paid_order_extends_the_plan(store):
    # Myket plans are consumables: a new token on an order already paid is a
    # second purchase, not a re-send, and must not be swallowed with a 2xx.
    order = _checkout(_auth())
    store.paid("tok-1")
    store.paid("tok-2")
    assert _verify(order, token="tok-1").status_code == 200
    [subscription] = _subscriptions()
    first_end = subscription.ends_at

    assert _verify(order, token="tok-2").status_code == 200
    [subscription] = _subscriptions()
    assert subscription.ends_at - first_end > timedelta(days=29)
    # Re-sending either token changes nothing.
    assert _verify(order, token="tok-2").status_code == 200
    assert _verify(order, token="tok-1").status_code == 200
    [subscription] = _subscriptions()
    assert subscription.ends_at - first_end < timedelta(days=31)
    db = _Session()
    try:
        paid = db.query(Payment).filter_by(plan_id="pro1", status="paid").all()
        assert len(paid) == 2
    finally:
        db.close()


def test_payload_package_and_sku_are_bound_before_myket_is_asked(store):
    order = _checkout(_auth())
    store.paid("tok-1")

    assert _verify(order, payload="another-order").status_code == 422
    assert _verify(order, package_name="com.evil.app").status_code == 422
    assert _verify(order, product_id="cheaper").status_code == 400
    assert store.calls == []


@pytest.fixture
def signing_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    settings.MYKET_RSA_PUBLIC_KEY = base64.b64encode(public).decode()
    return key


def _signed(key, order: str, token="tok-1") -> dict:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    original = json.dumps({"packageName": settings.MYKET_PACKAGE_NAME,
                           "productId": SKU, "purchaseToken": token,
                           "purchaseState": 0, "developerPayload": order})
    signature = key.sign(original.encode(), padding.PKCS1v15(), hashes.SHA1())
    return {"original_json": original,
            "data_signature": base64.b64encode(signature).decode()}


def test_myket_receipt_signature_is_checked_server_side(store, signing_key):
    order = _checkout(_auth())
    store.paid("tok-1")
    assert _verify(order, **_signed(signing_key, order)).status_code == 200

    other = _checkout(_auth("09120000002"))
    store.paid("tok-2")
    tampered = _signed(signing_key, other, token="tok-2")
    tampered["original_json"] = tampered["original_json"].replace("tok-2", "tok-x")
    res = _verify(other, token="tok-x", **tampered)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "RECEIPT_INVALID"


def _gateway(status, body):
    seen = {}

    def http_post(url, headers, payload, timeout):
        seen.update(url=url, headers=headers, payload=payload, timeout=timeout)
        if isinstance(body, Exception):
            raise body
        return status, body

    return MyketGateway("ir.pandra.bot", "access-secret", http_post=http_post), seen


def test_adapter_posts_token_to_the_official_verify_endpoint():
    gateway, seen = _gateway(200, {"purchaseState": 0,
                                   "purchaseToken": "tok-secret",
                                   "tokenId": "tok-secret"})
    verdict = gateway.verify_receipt(Payment(id="p"), "tok/secret", SKU)

    assert verdict.status == "paid"
    assert seen["url"] == ("https://developer.myket.ir/api/partners/applications/"
                           "ir.pandra.bot/purchases/products/1month/verify")
    assert seen["headers"] == {"X-Access-Token": "access-secret",
                               "Content-Type": "application/json"}
    assert seen["payload"] == {"tokenId": "tok/secret"}
    assert "purchaseToken" not in verdict.raw
    assert "tokenId" not in verdict.raw


def test_adapter_only_accepts_purchase_state_zero_and_retries_transport_errors(caplog):
    gateway, _ = _gateway(200, {"purchaseState": 1})
    assert gateway.verify_receipt(Payment(id="p"), "tok", SKU).status == "failed"

    gateway, _ = _gateway(500, {"error": "server"})
    assert gateway.verify_receipt(Payment(id="p"), "tok", SKU).status == "pending"

    gateway, _ = _gateway(0, URLError("https://x/tok-secret"))
    assert gateway.verify_receipt(Payment(id="p"), "tok-secret", SKU).status == "pending"
    assert "tok-secret" not in caplog.text and "access-secret" not in caplog.text


def test_the_myket_adapter_accepts_a_bamboo_product():
    seen = {}

    def http_post(url, headers, payload, timeout):
        seen["url"] = url
        return 200, {"purchaseState": 0}
    gw = MyketGateway("ir.pandra.bot", "access-secret", http_post=http_post)
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo20").status == "paid"
    assert seen["url"].endswith("/purchases/products/bamboo20/verify")
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").status == "paid"
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo").reason == "unsupported_product"


def test_adapter_accepts_a_new_plan_sku_and_refuses_a_malformed_one():
    gateway, seen = _gateway(200, {"purchaseState": 0})
    assert gateway.verify_receipt(Payment(id="p"), "tok", "6month").status == "paid"
    assert seen["url"].endswith("/purchases/products/6month/verify")
    gateway, seen = _gateway(200, {"purchaseState": 0})
    v = gateway.verify_receipt(Payment(id="p"), "tok", "trial_subscription")
    assert (v.status, v.reason) == ("failed", "unsupported_product") and seen == {}
    gateway, seen = _gateway(200, {"purchaseState": 0})
    v = gateway.verify_receipt(Payment(id="p"), "tok", "has space")
    assert (v.status, v.reason) == ("failed", "unsupported_product") and seen == {}
