#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A discount redemption is settled on a successful verified purchase and
released when the store refuses the receipt; a pending or refused receipt
never burns the code."""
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
from backend.app.models.billing import (
    CreditPack, DiscountCode, DiscountRedemption, Payment, Plan)
from backend.app.services.billing import gateways
from backend.app.services.billing.gateways import Verdict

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


def _checkout(auth, channel="myket", pack="b20", code=None):
    body = {"credit_pack_id": pack, "channel": channel}
    if code is not None:
        body["discount_code"] = code
    return client.post("/api/app/billing/checkout", json=body, headers=auth)


def _verify(channel, order, token="tok-1", product="bamboo20"):
    return client.post(f"/api/app/billing/{channel}/verify", json={
        "order": order, "product_id": product, "purchase_token": token,
        "payload": order, "package_name": "ir.pandra.bot"})


def test_a_paid_discounted_purchase_marks_the_redemption_paid(store):
    db = _Session(); _code(db); db.close()
    auth = _auth()
    order = _checkout(auth, channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    store.paid("tok-1")
    assert _verify("bazaar", order).status_code == 200
    db = _Session()
    redemption = db.query(DiscountRedemption).one()
    code = db.query(DiscountCode).one()
    assert redemption.status == "paid"
    assert redemption.settled_at is not None
    assert code.paid_uses == 1
    db.close()


def test_re_verifying_the_same_purchase_does_not_double_count(store):
    db = _Session(); _code(db); db.close()
    auth = _auth()
    order = _checkout(auth, channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    store.paid("tok-1")
    _verify("bazaar", order); _verify("bazaar", order)
    db = _Session()
    assert db.query(DiscountCode).one().paid_uses == 1
    db.close()


def test_a_second_purchase_on_a_paid_order_is_its_own_redemption(store):
    """An unseen token on an already-paid order takes `_repeat_order`: it is a
    new purchase, so it gets its own Payment, its own paid redemption, and
    counts a second use — the same code and discount as the first."""
    db = _Session(); code_id = _code(db).id; db.close()
    auth = _auth()
    order = _checkout(auth, channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    store.paid("tok-1")
    assert _verify("bazaar", order, token="tok-1").status_code == 200
    store.paid("tok-2")
    assert _verify("bazaar", order, token="tok-2").status_code == 200

    db = _Session()
    try:
        redemptions = db.query(DiscountRedemption).all()
        assert len(redemptions) == 2
        assert {r.status for r in redemptions} == {"paid"}
        assert db.query(DiscountCode).one().paid_uses == 2
        payments = db.query(Payment).all()
        assert len(payments) == 2
        first = next(p for p in payments if p.id == order)
        second = next(p for p in payments if p.id != order)
        assert second.discount_code_id == code_id == first.discount_code_id
        assert second.discount_amount_rials == first.discount_amount_rials
    finally:
        db.close()


def test_a_refused_receipt_releases_the_reservation(store):
    db = _Session(); _code(db, max_uses=1); db.close()
    auth = _auth()
    order = _checkout(auth, channel="bazaar", pack="b20", code="YALDA25").json()["payment_id"]
    assert _verify("bazaar", order, token="nope").status_code == 422
    db = _Session()
    assert db.query(DiscountRedemption).one().status == "released"
    db.close()
