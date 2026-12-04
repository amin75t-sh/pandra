#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Order lookup for a discounted Bazaar order: the app asks what the order
buys, and a client that speaks `dynamic_price` gets a signed, short-lived
token carrying the final price. A plain order keeps exactly today's shape."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import CreditPack, DiscountCode, Payment, Plan

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)
client = TestClient(app)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    for key, value in (("MYKET_ACCESS_TOKEN", "m"), ("MYKET_RSA_PUBLIC_KEY", ""),
                       ("MYKET_PACKAGE_NAME", "ir.pandra.bot"),
                       ("BAZAAR_API_SECRET", "b"), ("BAZAAR_RSA_PUBLIC_KEY", ""),
                       ("BAZAAR_PACKAGE_NAME", "ir.pandra.bot"),
                       ("DISCOUNT_CODES_ENABLED", True),
                       ("BAZAAR_DISCOUNT_KEY", "test-key"),
                       ("DISCOUNT_ORDER_TTL_SECONDS", 7200)):
        monkeypatch.setattr(settings, key, value)
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True, limits={}))
    db.add(CreditPack(id="b20", key="bamboo-20", title_fa="۲۰ بامبو", credits=20,
                      price_rials=500_000,
                      gateway_skus={"myket": "bamboo20", "bazaar": "bamboo20"}))
    db.commit()
    db.close()
    yield


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _code(db, **over):
    now = _utcnow()
    fields = dict(code="YALDA25", title_fa="یلدا", kind="percent", value=25,
                  valid_from=now - timedelta(hours=1),
                  valid_to=now + timedelta(days=1))
    fields.update(over)
    row = DiscountCode(**fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _checkout(auth, channel="bazaar", pack="b20", code=None):
    body = {"credit_pack_id": pack, "channel": channel}
    if code is not None:
        body["discount_code"] = code
    return client.post("/api/app/billing/checkout", json=body, headers=auth)


def _purchase(order, store, supports=None):
    params = {"store": store}
    if supports is not None:
        params["supports"] = supports
    return client.get(f"/api/app/billing/orders/{order}/purchase", params=params)


def test_a_discounted_order_gets_a_signed_token_with_the_final_price():
    db = _Session(); _code(db); db.close()
    order = _checkout(_auth(), channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    res = _purchase(order, "bazaar", supports="dynamic_price")
    assert res.status_code == 200
    body = res.json()
    assert body["price_rials"] == 375_000          # 500,000 - 25%
    claims = jwt.decode(body["dynamic_price_token"], "test-key", algorithms=["HS256"])
    assert claims["price"] == 375_000 and claims["sku"] == "bamboo20"
    assert claims["package_name"] == "ir.pandra.bot" and claims["nonce"] == order


def test_a_plain_order_gets_no_token():
    order = _checkout(_auth(), channel="bazaar", pack="b20").json()["payment_id"]
    body = _purchase(order, "bazaar", supports="dynamic_price").json()
    assert body["dynamic_price_token"] is None


def test_a_discounted_order_needs_supports_dynamic_price():
    db = _Session(); _code(db); db.close()
    order = _checkout(_auth(), channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    assert _purchase(order, "bazaar").status_code == 404


def test_a_discounted_order_after_ttl_is_gone():
    db = _Session(); _code(db); db.close()
    order = _checkout(_auth(), channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    db = _Session()
    payment = db.get(Payment, order)
    payment.created_at = _utcnow() - timedelta(hours=3)
    db.commit(); db.close()
    assert _purchase(order, "bazaar", supports="dynamic_price").status_code == 404


def test_a_disabled_code_is_gone_at_lookup():
    db = _Session(); _code(db); db.close()
    order = _checkout(_auth(), channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    db = _Session()
    db.query(DiscountCode).update({"is_active": False})
    db.commit(); db.close()
    assert _purchase(order, "bazaar", supports="dynamic_price").status_code == 404


def test_missing_signing_key_is_503(monkeypatch):
    db = _Session(); _code(db); db.close()
    order = _checkout(_auth(), channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    monkeypatch.setattr(settings, "BAZAAR_DISCOUNT_KEY", "")
    assert _purchase(order, "bazaar", supports="dynamic_price").status_code == 503
