#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The discount preview endpoint and the plans capability flag: a learner can
see what a code does before buying, and only Bazaar (with the feature
configured) advertises that it accepts codes."""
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


def test_validate_returns_the_discounted_price():
    db = _Session(); _code(db); db.close()
    res = client.post("/api/app/billing/discount/validate", headers=_auth(), json={
        "code": " yalda25 ", "credit_pack_id": "b20", "channel": "bazaar"})
    assert res.status_code == 200
    assert res.json() == {"valid": True, "code": "YALDA25",
                          "discount_rials": 125_000, "final_price_rials": 375_000,
                          "message": None}


def test_validate_explains_a_rejection_inline():
    db = _Session(); _code(db, valid_to=_utcnow() - timedelta(minutes=1)); db.close()
    body = client.post("/api/app/billing/discount/validate", headers=_auth(), json={
        "code": "YALDA25", "credit_pack_id": "b20", "channel": "bazaar"}).json()
    assert body["valid"] is False
    assert body["message"] == "این کد منقضی شده است."


def _checkout_pack(auth, code="YALDA25"):
    return client.post("/api/app/billing/checkout", headers=auth, json={
        "credit_pack_id": "b20", "channel": "bazaar", "discount_code": code})


def _validate_pack(auth):
    return client.post("/api/app/billing/discount/validate", headers=auth, json={
        "code": "YALDA25", "credit_pack_id": "b20", "channel": "bazaar"}).json()


def test_validate_an_expired_code_even_with_a_pending_order():
    """A still-pending order is reused by checkout, so the preview must not
    report its stored discount once the code's window has closed: checkout
    would refuse it and the learner would hit a dead end after paying."""
    db = _Session(); _code(db); db.close()
    auth = _auth()
    assert _checkout_pack(auth).status_code == 200
    db = _Session()
    row = db.query(DiscountCode).one()
    row.valid_to = _utcnow() - timedelta(minutes=1)
    db.commit(); db.close()

    body = _validate_pack(auth)
    assert body["valid"] is False
    assert body["message"] == "این کد منقضی شده است."
    assert body["final_price_rials"] == 500_000


def test_validate_a_disabled_code_even_with_a_pending_order():
    db = _Session(); _code(db); db.close()
    auth = _auth()
    assert _checkout_pack(auth).status_code == 200
    db = _Session()
    row = db.query(DiscountCode).one()
    row.is_active = False
    db.commit(); db.close()

    body = _validate_pack(auth)
    assert body["valid"] is False
    assert body["message"] == "این کد غیرفعال شده است."
    assert body["final_price_rials"] == 500_000


def test_validate_needs_a_session():
    assert client.post("/api/app/billing/discount/validate",
                       json={"code": "YALDA25", "credit_pack_id": "b20",
                             "channel": "bazaar"}).status_code == 401


def test_plans_advertise_discounts_only_on_bazaar_when_enabled():
    auth = _auth()
    assert client.get("/api/app/billing/plans?channel=bazaar", headers=auth).json()["dynamic_discount"] is True
    assert client.get("/api/app/billing/plans?channel=myket", headers=auth).json()["dynamic_discount"] is False
    assert client.get("/api/app/billing/plans?channel=web", headers=auth).json()["dynamic_discount"] is False


def test_plans_hide_discounts_when_the_flag_is_off(monkeypatch):
    monkeypatch.setattr(settings, "DISCOUNT_CODES_ENABLED", False)
    assert client.get("/api/app/billing/plans?channel=bazaar",
                      headers=_auth()).json()["dynamic_discount"] is False


def test_checkout_accepts_a_code_and_rejects_an_unknown_one():
    db = _Session(); _code(db); db.close()
    auth = _auth()
    ok = _checkout_plan(auth, "YALDA25")
    assert ok.status_code == 200
    bad = _checkout_plan(auth, "NOPE123")
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "DISCOUNT_CODE_UNKNOWN"


def _user_id(phone: str) -> str:
    db = _Session()
    try:
        return db.query(User).filter(User.phone == normalize_phone(phone)).one().id
    finally:
        db.close()


def test_validate_refuses_a_code_bound_to_someone_else():
    owner = _auth("09120000001")
    db = _Session(); _code(db, user_id=_user_id("09120000001")); db.close()
    body = {"code": "YALDA25", "credit_pack_id": "b20", "channel": "bazaar"}
    assert client.post("/api/app/billing/discount/validate", headers=owner,
                       json=body).json()["valid"] is True
    other = client.post("/api/app/billing/discount/validate",
                        headers=_auth("09120000002"), json=body).json()
    assert other["valid"] is False
    assert other["message"] == "این کد برای حساب شما نیست."
