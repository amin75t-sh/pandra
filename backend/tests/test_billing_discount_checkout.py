#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A discount code is redeemed at Bazaar checkout: the pending order carries the
final price and a `reserved` redemption, and repeated checkouts reuse it."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.utils.phone import normalize_phone
from backend.app.models.billing import (
    CreditPack, DiscountCode, DiscountRedemption, Payment, Plan)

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
    db.add(Plan(id="p6", key="six", title_fa="۶ ماهه", price_rials=1_000_000,
                duration_days=180, limits={}, gateway_skus={"bazaar": "pandra_plan_6m"}))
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


def _checkout_plan(auth, code=None, plan="p6"):
    body = {"plan_id": plan, "channel": "bazaar"}
    if code is not None:
        body["discount_code"] = code
    return client.post("/api/app/billing/checkout", json=body, headers=auth)


def test_a_discounted_checkout_stores_the_final_price_and_reserves():
    db = _Session(); _code(db); db.close()
    res = _checkout_plan(_auth(), "YALDA25")
    assert res.status_code == 200, res.text
    db = _Session()
    payment = db.get(Payment, res.json()["payment_id"])
    assert payment.amount_rials == 750_000
    assert payment.discount_amount_rials == 250_000
    redemption = db.query(DiscountRedemption).one()
    assert (redemption.status, redemption.amount_rials) == ("reserved", 250_000)
    db.close()


def test_a_repeated_checkout_with_the_same_code_reuses_the_order():
    db = _Session(); _code(db); db.close()
    auth = _auth()
    first = _checkout_plan(auth, "YALDA25").json()["payment_id"]
    second = _checkout_plan(auth, "YALDA25").json()["payment_id"]
    assert first == second


def test_adding_a_code_to_a_pending_order_creates_a_new_one():
    auth = _auth()
    plain = _checkout_plan(auth).json()["payment_id"]
    db = _Session(); _code(db); db.close()
    discounted = _checkout_plan(auth, "YALDA25").json()["payment_id"]
    assert discounted != plain


def test_a_code_scoped_to_plans_does_not_touch_packs():
    db = _Session()
    code = _code(db, scope_plan_ids=["other"])
    db.close()
    res = client.post("/api/app/billing/checkout", json={
        "credit_pack_id": "b20", "channel": "bazaar", "discount_code": "YALDA25"},
        headers=_auth())
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "DISCOUNT_NOT_APPLICABLE"


def test_an_expired_code_is_refused():
    db = _Session()
    _code(db, valid_to=_utcnow() - timedelta(minutes=1))
    db.close()
    res = _checkout_plan(_auth(), "YALDA25")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "DISCOUNT_CODE_EXPIRED"


def test_a_code_is_refused_outside_bazaar():
    db = _Session(); _code(db); db.close()
    res = client.post("/api/app/billing/checkout", json={
        "credit_pack_id": "b20", "channel": "myket", "discount_code": "YALDA25"},
        headers=_auth())
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "DISCOUNT_WRONG_CHANNEL"


def test_a_code_is_refused_on_the_web_channel():
    # `_store_checkout` never runs on the web channel, so a code must be
    # refused up front rather than silently ignored on a redirect checkout.
    db = _Session(); _code(db); db.close()
    res = client.post("/api/app/billing/checkout", json={
        "credit_pack_id": "b20", "channel": "web", "discount_code": "YALDA25"},
        headers=_auth())
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "DISCOUNT_WRONG_CHANNEL"


def test_the_last_slot_can_be_reserved_only_once():
    db = _Session(); _code(db, max_uses=1); db.close()
    assert _checkout_plan(_auth("09120000001"), "YALDA25").status_code == 200
    res = _checkout_plan(_auth("09120000002"), "YALDA25")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "DISCOUNT_LIMIT_REACHED"


def test_a_user_cannot_take_the_code_twice():
    db = _Session(); _code(db, max_uses_per_user=1); db.close()
    auth = _auth()
    first = _checkout_plan(auth, "YALDA25").json()["payment_id"]
    db = _Session()
    db.get(Payment, first).status = "paid"          # the reuse window no longer applies
    db.query(DiscountRedemption).update({"status": "paid"})
    db.commit(); db.close()
    res = _checkout_plan(auth, "YALDA25")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "DISCOUNT_USER_LIMIT"


def test_a_discounted_order_older_than_ttl_is_not_reused():
    db = _Session(); _code(db); db.close()
    auth = _auth()
    first = _checkout_plan(auth, "YALDA25").json()["payment_id"]
    db = _Session()
    payment = db.get(Payment, first)
    payment.created_at = _utcnow() - timedelta(hours=3)
    db.commit(); db.close()
    second = _checkout_plan(auth, "YALDA25").json()["payment_id"]
    assert second != first



def _user_id(phone: str) -> str:
    db = _Session()
    try:
        return db.query(User).filter(User.phone == normalize_phone(phone)).one().id
    finally:
        db.close()


def test_a_user_bound_code_works_for_its_learner():
    auth = _auth("09120000003")
    db = _Session(); _code(db, user_id=_user_id("09120000003")); db.close()
    assert _checkout_plan(auth, "YALDA25").status_code == 200


def test_a_user_bound_code_is_refused_for_another_learner():
    owner = _auth("09120000001")
    db = _Session(); _code(db, user_id=_user_id("09120000001")); db.close()
    assert _checkout_plan(owner, "YALDA25").status_code == 200
    res = _checkout_plan(_auth("09120000002"), "YALDA25")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "DISCOUNT_NOT_FOR_YOU"
