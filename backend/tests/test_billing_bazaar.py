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
from backend.app.models.billing import CreditLot, Payment, Plan, Subscription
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
SKU = "1month"
BAMBOO_SKU = "pandra_1m"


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
    body = {"order": order, "product_id": product_id, "purchase_token": token,
            "payload": order, "package_name": "ir.pandra.bot", **extra}
    return client.post("/api/app/billing/bazaar/verify",
                       json={k: v for k, v in body.items() if v is not None})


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


def _plan_lots():
    db = _Session()
    try:
        return db.query(CreditLot).filter_by(source="plan").order_by(CreditLot.ref).all()
    finally:
        db.close()


def _bamboo_verify(store, days=30):
    db = _Session()
    db.add(Plan(id="bam1", key="bamboo-1m", title_fa="بامبو", price_rials=700_000,
                duration_days=30, limits={}, gateway_skus={"bazaar": BAMBOO_SKU},
                period_credits=150))
    db.commit()
    db.close()
    order = _checkout(_auth(), "bam1")
    until = store.active("tok-b", days=days)
    return order, until, _verify(order, token="tok-b", product_id=BAMBOO_SKU)


def test_store_repeat_report_with_drift_grants_once(store):
    order, until, res = _bamboo_verify(store)
    assert res.status_code == 200, res.text
    store.verdicts["tok-b"].valid_until = until + timedelta(seconds=40)
    assert _verify(order, token="tok-b", product_id=BAMBOO_SKU).status_code == 200
    [lot] = _plan_lots()
    assert lot.amount == 150


def test_store_renewal_grants_next_period(store):
    order, first, _ = _bamboo_verify(store)
    later = store.active("tok-b", days=60)
    _verify(order, token="tok-b", product_id=BAMBOO_SKU)
    [sub] = _subscriptions()
    lots = _plan_lots()
    assert [l.ref for l in lots] == [f"plan:{sub.id}:1", f"plan:{sub.id}:2"]
    assert [l.expires_at for l in lots] == [first, later]


def test_store_late_first_receipt_still_grants_the_next_renewal(store):
    """The first receipt reaches us 20 days into the store's period: only 10
    days are left on it. The renewal after it is a new period all the same."""
    order, _, res = _bamboo_verify(store, days=10)
    assert res.status_code == 200, res.text
    assert len(_plan_lots()) == 1
    store.active("tok-b", days=40)
    _verify(order, token="tok-b", product_id=BAMBOO_SKU)
    assert [l.amount for l in _plan_lots()] == [150, 150]


def test_store_31_day_cadence_grants_one_lot_per_renewal(store):
    """The store bills every 31 days on a 30-day plan: each renewal is one
    period, however far the two calendars drift apart."""
    order, first, _ = _bamboo_verify(store, days=31)
    for i in range(1, 18):
        store.verdicts["tok-b"].valid_until = first + timedelta(days=31 * i)
        _verify(order, token="tok-b", product_id=BAMBOO_SKU)
        assert len(_plan_lots()) == i + 1, f"renewal {i}"


def test_store_lapsed_subscription_re_reported_grants_one_lot(store):
    """A subscription that lapsed for months and is then reported renewed was
    paid for once: one new lot, not one per month it was away."""
    order, _, _ = _bamboo_verify(store)
    db = _Session()
    sub = db.query(Subscription).one()
    sub.starts_at -= timedelta(days=90)
    sub.ends_at -= timedelta(days=90)
    for lot in db.query(CreditLot).filter_by(source="plan"):
        lot.expires_at = sub.ends_at
    db.commit()
    db.close()
    store.active("tok-b", days=30)
    _verify(order, token="tok-b", product_id=BAMBOO_SKU)
    assert [l.amount for l in _plan_lots()] == [150, 150]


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


# ---- payload / package / token binding --------------------------------------
def test_a_payload_that_is_not_this_learners_order_is_refused_without_a_key(store):
    mine = _checkout(_auth("09120000002"))
    victims = _checkout(_auth("09120000001"))
    store.active("tok-1")
    res = _verify(mine, payload=victims)
    assert res.status_code == 422 and res.json()["error"]["code"] == "RECEIPT_INVALID"
    assert store.calls == [] and _subscriptions() == []


def test_a_missing_payload_is_refused(store):
    order = _checkout(_auth())
    store.active("tok-1")
    assert _verify(order, payload=None).status_code == 422


def test_an_earlier_order_of_the_same_learner_is_an_accepted_payload(store):
    """A restored subscription carries the order it was first bought with."""
    auth = _auth()
    first = _checkout(auth)
    store.active("tok-1")
    _verify(first)
    # Pending orders are reused, so make the first one settle before a new one.
    second = _checkout(auth)
    assert second != first
    assert _verify(second, payload=first).status_code == 200


def test_another_package_is_refused(store):
    order = _checkout(_auth())
    store.active("tok-1")
    assert _verify(order, package_name="com.evil.app").status_code == 422


def test_the_trial_subscription_never_becomes_a_paid_plan(store):
    order = _checkout(_auth())
    store.active("tok-1")
    res = _verify(order, product_id="trial_subscription")
    assert res.status_code == 400 and store.calls == []
    assert _subscriptions() == []


def test_the_purchase_token_is_stored_hashed_and_a_repeat_is_idempotent(store):
    import hashlib
    order = _checkout(_auth())
    store.active("tok-secret", linked="")
    assert _verify(order, token="tok-secret").status_code == 200
    payment = _payment(order)
    assert payment.purchase_token_hash == hashlib.sha256(b"tok-secret").hexdigest()
    assert "tok-secret" not in json.dumps([payment.gateway_ref, payment.raw])
    assert _verify(order, token="tok-secret").status_code == 200
    assert len(_subscriptions()) == 1


def test_the_same_token_cannot_credit_a_second_account(store):
    store.active("tok-9", linked="")
    assert _verify(_checkout(_auth("09120000001")), token="tok-9").status_code == 200
    res = _verify(_checkout(_auth("09120000002")), token="tok-9")
    assert res.status_code == 409 and len(_subscriptions()) == 1


def test_provider_fields_are_kept_on_the_payment(store):
    order = _checkout(_auth())
    until = _now() + timedelta(days=30)
    store.verdicts["tok-1"] = Verdict(
        status="paid", gateway_ref="linked-1", valid_until=until,
        initiation_at=_now(), auto_renewing=True, raw={"kind": "x"})
    _verify(order)
    p = _payment(order)
    assert (p.product_id, p.valid_until, p.auto_renewing) == (SKU, until, True)
    assert p.initiation_at is not None


def test_checkout_is_idempotent_while_an_order_is_open():
    auth = _auth()
    assert _checkout(auth) == _checkout(auth)


def test_an_expired_renewal_does_not_move_the_end_date_back(store):
    order = _checkout(_auth())
    first = store.active("tok-1", days=60)
    _verify(order)
    store.active("tok-1", days=10)
    _verify(order)
    [sub] = _subscriptions()
    assert sub.ends_at == first


# ---- the adapter, against Bazaar's documented responses ---------------------
KIND = "androidpublisher#subscriptionPurchase"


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


def _body(until=datetime(2026, 2, 1), **extra):
    return {"kind": KIND, "validUntilTimestampMsec": str(_ms(until)),
            "initiationTimestampMsec": str(_ms(datetime(2025, 12, 1))),
            "autoRenewing": True, **extra}


def test_adapter_asks_the_subscription_purchase_endpoint_with_the_pishkhan_header():
    gw, seen = _gateway(404, {"error": "not_found"})
    gw.verify_receipt(Payment(id="p"), "tok/1", SKU)
    assert seen["url"] == ("https://pardakht.cafebazaar.ir/devapi/v2/api/applications/"
                           "ir.pandra.bot/subscriptions/1month/purchases/tok%2F1")
    assert seen["headers"] == {"CAFEBAZAAR-PISHKHAN-API-SECRET": "secret"}


def test_adapter_active_subscription_is_paid_until_bazaars_date():
    gw, _ = _gateway(200, _body(linkedSubscriptionToken="linked-9"))
    v = gw.verify_receipt(Payment(id="p"), "tok", SKU)
    assert (v.status, v.gateway_ref, v.valid_until, v.auto_renewing) == \
        ("paid", "linked-9", datetime(2026, 2, 1), True)
    assert v.initiation_at == datetime(2025, 12, 1)
    assert "linkedSubscriptionToken" not in v.raw


def test_adapter_a_200_for_an_ended_subscription_is_not_a_purchase():
    """Bazaar's own warning: success is not proof, compare validUntil."""
    gw, _ = _gateway(200, _body(until=datetime(2025, 12, 15)))
    v = gw.verify_receipt(Payment(id="p"), "tok", SKU)
    assert (v.status, v.reason) == ("failed", "expired")


def test_adapter_a_response_of_the_wrong_kind_is_refused():
    gw, _ = _gateway(200, {**_body(), "kind": "androidpublisher#other"})
    assert gw.verify_receipt(Payment(id="p"), "tok", SKU).reason == "unexpected_kind"


def test_adapter_a_response_without_valid_until_is_not_paid():
    gw, _ = _gateway(200, {"kind": KIND})
    assert gw.verify_receipt(Payment(id="p"), "tok", SKU).status == "pending"


def test_adapter_refuses_products_outside_the_allowlist_without_calling_bazaar():
    gw, seen = _gateway(200, _body())
    v = gw.verify_receipt(Payment(id="p"), "tok", "trial_subscription")
    assert (v.status, v.reason) == ("failed", "unsupported_product") and seen == {}


def test_adapter_only_not_found_means_not_purchased():
    gw, _ = _gateway(404, {"error": "not_found"})
    assert gw.verify_receipt(Payment(id="p"), "tok", SKU).status == "failed"
    # A wrong package name or secret is our misconfiguration, not a refusal.
    for status, body in ((404, {"error": "invalid_value"}), (401, {}), (500, {})):
        gw, _ = _gateway(status, body)
        assert gw.verify_receipt(Payment(id="p"), "tok", SKU).status == "pending"


def test_adapter_unreachable_bazaar_is_pending_and_logs_no_token(caplog):
    gw, _ = _gateway(0, URLError("https://x/purchases/tok-secret"))
    assert gw.verify_receipt(Payment(id="p"), "tok-secret", SKU).status == "pending"
    assert "tok-secret" not in caplog.text and "secret" not in caplog.text.replace(
        "tok-secret", "")


def test_new_cafebazaar_env_names_win_and_the_old_ones_still_work():
    from backend.app.config import Settings
    new = Settings(_env_file=None, CAFEBAZAAR_PISHKHAN_API_SECRET="n",
                   CAFEBAZAAR_PACKAGE_NAME="a.b", BAZAAR_API_SECRET="old")
    assert (new.BAZAAR_API_SECRET, new.BAZAAR_PACKAGE_NAME) == ("n", "a.b")
    old = Settings(_env_file=None, BAZAAR_API_SECRET="old")
    assert old.BAZAAR_API_SECRET == "old" and old.BAZAAR_PACKAGE_NAME == "ir.pandra.bot"


# ---- end to end through the real adapter, Bazaar's HTTP mocked -------------------
def test_verify_endpoint_through_the_real_adapter_with_a_mocked_bazaar(monkeypatch):
    calls = []
    until = _now() + timedelta(days=30)
    answers = iter([(500, {}), (200, _body(until=until, linkedSubscriptionToken="L1"))])

    def fake_get(url, headers, timeout):
        calls.append((url, headers))
        return next(answers)
    monkeypatch.setattr(gateways, "_http_get", fake_get)
    auth = _auth()
    order = _checkout(auth)

    # A 5xx from Bazaar is retryable and grants nothing.
    assert _verify(order).status_code == 503
    assert _payment(order).status == "pending" and _subscriptions() == []
    # Retry succeeds.
    assert _verify(order).status_code == 200
    assert _payment(order).status == "paid"
    assert calls[0][0].endswith("/subscriptions/1month/purchases/tok-1")
    assert calls[0][1] == {"CAFEBAZAAR-PISHKHAN-API-SECRET": "pishkhan-secret"}
    [sub] = _subscriptions()
    assert sub.ends_at == until.replace(microsecond=0) or abs((sub.ends_at - until).total_seconds()) < 1


INAPP = "androidpublisher#inappPurchase"


def test_a_bamboo_sku_is_checked_on_the_inapp_purchase_endpoint():
    gw, seen = _gateway(404, {"error": "not_found"})
    gw.verify_receipt(Payment(id="p"), "tok/1", "bamboo20")
    assert seen["url"] == ("https://pardakht.cafebazaar.ir/devapi/v2/api/validate/"
                           "ir.pandra.bot/inapp/bamboo20/purchases/tok%2F1/")
    assert seen["headers"] == {"CAFEBAZAAR-PISHKHAN-API-SECRET": "secret"}


def test_a_paid_bamboo_purchase_is_paid_whatever_its_consumption_state():
    for consumed in (0, 1):
        gw, _ = _gateway(200, {"kind": INAPP, "purchaseState": 0,
                               "consumptionState": consumed,
                               "developerPayload": "p", "purchaseTime": 1414181378566})
        verdict = gw.verify_receipt(Payment(id="p"), "tok", "bamboo20")
        assert verdict.status == "paid"
        assert verdict.gateway_ref == ""
        assert verdict.raw["consumptionState"] == consumed


def test_a_refunded_bamboo_purchase_is_refused():
    gw, _ = _gateway(200, {"kind": INAPP, "purchaseState": 1, "consumptionState": 1})
    verdict = gw.verify_receipt(Payment(id="p"), "tok", "bamboo20")
    assert (verdict.status, verdict.reason) == ("failed", "purchase_state_1")


def test_a_bamboo_answer_of_the_wrong_kind_is_refused():
    gw, _ = _gateway(200, {"kind": KIND, "purchaseState": 0})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo20").reason == "unexpected_kind"


def test_an_unknown_bamboo_purchase_is_refused_and_other_errors_stay_pending():
    gw, _ = _gateway(404, {"error": "not_found"})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo20").status == "failed"
    gw, _ = _gateway(404, {"error": "invalid_value"})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo20").status == "pending"
    gw, _ = _gateway(500, {})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo20").status == "pending"
    gw, _ = _gateway(0, URLError("down"))
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo20").status == "pending"
    gw, _ = _gateway(200, {"kind": INAPP, "purchaseState": "x"})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo20").status == "pending"


def test_the_bare_prefix_is_not_a_bamboo_sku():
    from backend.app.services.billing.gateways import is_bamboo_sku
    for sku in ("bamboo20", "bamboo100", "bamboo300", "bamboo_50", "bamboo_"):
        assert is_bamboo_sku(sku), sku
    assert not is_bamboo_sku("bamboo")
    assert not is_bamboo_sku(None)
    assert not is_bamboo_sku("1month")
    assert not is_bamboo_sku("trial_subscription")


def test_adapter_a_new_plan_sku_goes_to_the_subscription_endpoint():
    gw, seen = _gateway(200, _body())
    gw.verify_receipt(Payment(id="p"), "tok-1", "6month")
    assert "url" in seen and "/subscriptions/6month/purchases/tok-1" in seen["url"]


def test_adapter_refuses_a_malformed_product_without_calling_bazaar():
    gw, seen = _gateway(200, _body())
    v = gw.verify_receipt(Payment(id="p"), "tok", "has space")
    assert (v.status, v.reason) == ("failed", "unsupported_product") and seen == {}



def test_a_paid_order_keeps_its_raw_when_the_store_is_unreachable_on_a_repeat(store):
    order = _checkout(_auth())
    store.active("tok-1")
    assert _verify(order).status_code == 200
    paid_raw = dict(_payment(order).raw)
    store.verdicts["tok-1"] = Verdict(status="pending", raw={"error": "URLError"},
                                      reason="unreachable")
    res = _verify(order)
    assert res.status_code == 503
    assert _payment(order).status == "paid" and _payment(order).raw == paid_raw


def test_the_order_is_locked_only_after_bazaar_has_answered(store, monkeypatch):
    """A row lock held across the store's HTTP round-trip ties up a pooled
    connection for every request queued behind it, and the verify route needs
    no bearer token (audit 2026-10-27, C5)."""
    from backend.app.repositories.billing_repository import BillingRepository
    events = []
    real_lock = BillingRepository.payment_by_id_for_update
    monkeypatch.setattr(BillingRepository, "payment_by_id_for_update",
                        lambda self, pid: (events.append("lock"), real_lock(self, pid))[1])
    real_verify = store.verify_receipt
    monkeypatch.setattr(store, "verify_receipt",
                        lambda *a: (events.append("store"), real_verify(*a))[1])
    auth = _auth()
    order = _checkout(auth)
    store.active("tok-1")
    assert _verify(order).status_code == 200
    assert events[:2] == ["store", "lock"]


def test_a_store_re_verify_never_writes_back_an_end_another_settle_moved(store):
    """This session already holds the subscription when another settle
    commits a later end. Moving the stale end to Bazaar's date would take
    back the days that settle just sold (audit 2026-10-27, A3)."""
    from backend.app.services.billing.billing_service import BillingService
    order = _checkout(_auth())
    until = store.active("tok-1", days=30)
    assert _verify(order).status_code == 200
    a = _Session()
    payment = a.get(Payment, order)
    seen = a.get(Subscription, payment.subscription_id)       # A holds end X
    b = _Session()
    b.get(Subscription, payment.subscription_id).ends_at = until + timedelta(days=60)
    b.commit()                                               # B: X + 60
    b.close()
    BillingService(a)._sync_store_subscription(payment, until + timedelta(days=15))
    a.commit()
    assert seen.ends_at == until + timedelta(days=60)
    a.close()
