#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The purchase flow end to end, against the mock gateway."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.models.billing import CreditLot, Payment, Plan, Subscription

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


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)

PRO_LIMITS = {"tutor.message": {"daily": 100, "monthly": 2000},
              "tutor.image_read": {"daily": 20, "monthly": 300}}


@pytest.fixture(autouse=True)
def _reset():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    original = settings.PAYMENT_GATEWAY
    settings.PAYMENT_GATEWAY = "mock"
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
                limits={"tutor.message": {"daily": 2, "monthly": 10}}))
    db.add(Plan(id="pro1", key="pro-1m", title_fa="حرفه‌ای یک‌ماهه", is_free=False,
                price_rials=500_000, duration_days=30, limits=dict(PRO_LIMITS)))
    db.add(Plan(id="bam1", key="bamboo-1m", title_fa="بامبو ماهانه", is_free=False,
                price_rials=700_000, duration_days=30, limits={}, period_credits=150))
    db.add(Plan(id="bam6", key="bamboo-6m", title_fa="بامبو شش‌ماهه", is_free=False,
                price_rials=3_000_000, duration_days=180, limits={}, period_credits=2400))
    db.add(Plan(id="old1", key="retired", title_fa="بازنشسته", is_free=False,
                is_archived=True, price_rials=1, duration_days=30, limits={}))
    db.commit()
    db.close()
    yield
    settings.PAYMENT_GATEWAY = original


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _buy(auth, plan_id="pro1") -> str:
    """Checkout then confirm; returns the gateway ref."""
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": plan_id, "channel": "web"}, headers=auth)
    assert res.status_code == 200, res.text
    db = _Session()
    # `.one()` would blow up the second time this helper runs — the renewal
    # test buys twice and each checkout leaves its own payment row behind.
    ref = (db.query(Payment).order_by(Payment.created_at.desc())
             .first().gateway_ref)
    db.close()
    client.get(f"/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)
    return ref


def test_plans_lists_purchasable_plans_only():
    body = client.get("/api/app/billing/plans", params={"channel": "web"},
                      headers=_auth()).json()
    keys = {p["key"] for p in body["plans"]}
    assert "pro-1m" in keys
    assert "retired" not in keys      # archived
    assert "free" not in keys         # not purchasable
    assert body["gateways"] == ["mock"]


def test_store_channel_is_offered_no_gateway_this_round(monkeypatch):
    # Independent of whatever secret the developer's own .env carries.
    monkeypatch.setattr(settings, "BAZAAR_API_SECRET", "")
    body = client.get("/api/app/billing/plans", params={"channel": "bazaar"},
                      headers=_auth()).json()
    assert body["gateways"] == []


def test_checkout_returns_a_redirect_url_and_a_pending_payment():
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "web"}, headers=_auth())
    assert res.status_code == 200
    assert res.json()["redirect_url"]
    db = _Session()
    pay = db.query(Payment).one()
    assert pay.status == "pending"
    assert pay.amount_rials == 500_000      # snapshotted from the plan
    db.close()


def test_a_confirmed_callback_activates_a_subscription_with_snapshots():
    auth = _auth()
    _buy(auth)
    db = _Session()
    sub = db.query(Subscription).one()
    assert sub.status == "active"
    assert sub.plan_key_snapshot == "pro-1m"
    assert sub.price_rials_snapshot == 500_000
    assert sub.limits_snapshot == PRO_LIMITS
    assert db.query(Payment).one().status == "paid"
    db.close()


def test_replaying_the_callback_does_not_buy_a_second_month():
    """The PSP retries and the learner refreshes; both land here."""
    auth = _auth()
    ref = _buy(auth)
    db = _Session()
    first_end = db.query(Subscription).one().ends_at
    db.close()

    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)

    db = _Session()
    assert db.query(Subscription).count() == 1
    assert db.query(Subscription).one().ends_at == first_end
    db.close()


def test_a_cancelled_payment_activates_nothing():
    auth = _auth()
    client.post("/api/app/billing/checkout",
                json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()
    client.get("/api/app/billing/callback/mock",
               params={"result": "cancel", "ref": ref}, follow_redirects=False)
    db = _Session()
    assert db.query(Subscription).count() == 0
    assert db.query(Payment).one().status == "failed"
    db.close()


def test_an_amount_mismatch_fails_rather_than_activating():
    auth = _auth()
    client.post("/api/app/billing/checkout",
                json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()
    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref, "amount": 1},
               follow_redirects=False)
    db = _Session()
    assert db.query(Subscription).count() == 0
    db.close()


def test_a_gateway_reported_amount_mismatch_fails_at_the_service_level(monkeypatch):
    """The test above drives MockGateway.verify(), which already rejects a
    mismatched amount before BillingService ever sees it (`reported !=
    payment.amount_rials` inside verify() itself) — so it cannot tell whether
    the service's OWN `verdict.amount_rials != payment.amount_rials` guard in
    handle_callback() is what's doing the work, or whether it could be
    deleted without either test noticing. This drives a gateway whose
    verify() reports "paid" with the wrong amount, so BillingService's guard
    is what has to catch it.
    """
    from backend.app.services.billing import gateways as gateways_module
    from backend.app.services.billing.gateways import Verdict

    auth = _auth()
    client.post("/api/app/billing/checkout",
                json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()

    class _WrongAmountGateway:
        name = "mock"

        def verify(self, payment, params):
            return Verdict(status="paid", amount_rials=1,
                           gateway_ref=ref, raw=dict(params))

    monkeypatch.setattr(gateways_module, "get_redirect_gateway",
                        lambda name: _WrongAmountGateway())
    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)
    db = _Session()
    assert db.query(Subscription).count() == 0
    assert db.query(Payment).one().status == "failed"
    db.close()


def test_buying_again_while_active_extends_rather_than_duplicating():
    auth = _auth()
    _buy(auth)
    db = _Session()
    first_end = db.query(Subscription).one().ends_at
    db.close()
    _buy(auth)
    db = _Session()
    actives = db.query(Subscription).filter_by(status="active").all()
    assert len(actives) == 1
    assert actives[0].ends_at > first_end
    db.close()


def test_renewing_while_active_re_snapshots_todays_caps_and_price():
    """A renewal is a new purchase of TODAY's terms at TODAY's price, not a
    top-up of the first purchase's terms. `checkout()` already snapshots
    today's price into the new Payment — freezing `limits_snapshot` on the
    extend path while charging that new price left a renewer permanently on
    their first purchase's caps even after staff raised them."""
    auth = _auth()
    _buy(auth)
    db = _Session()
    before = db.query(Subscription).one()
    assert before.limits_snapshot == PRO_LIMITS
    plan = db.query(Plan).filter_by(key="pro-1m").one()
    plan.price_rials = 750_000
    plan.limits = {"tutor.message": {"daily": 999, "monthly": 9999},
                   "tutor.image_read": {"daily": 999, "monthly": 9999}}
    db.commit()
    db.close()

    _buy(auth)

    db = _Session()
    actives = db.query(Subscription).filter_by(status="active").all()
    assert len(actives) == 1
    renewed = actives[0]
    assert renewed.limits_snapshot == {
        "tutor.message": {"daily": 999, "monthly": 9999},
        "tutor.image_read": {"daily": 999, "monthly": 9999}}
    assert renewed.price_rials_snapshot == 750_000
    db.close()


def test_checkout_refuses_an_archived_plan():
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "old1", "channel": "web"}, headers=_auth())
    assert res.status_code == 400


def test_me_reports_the_free_plan_before_any_purchase():
    body = client.get("/api/app/billing/me", headers=_auth()).json()
    assert body["plan"]["key"] == "free"
    assert body["features"]["tutor.image_read"]["locked"] is True


def test_me_reports_the_paid_plan_and_unlocks_after_purchase():
    auth = _auth()
    _buy(auth)
    body = client.get("/api/app/billing/me", headers=auth).json()
    assert body["plan"]["key"] == "pro-1m"
    assert body["plan"]["ends_at"]
    assert body["features"]["tutor.image_read"]["locked"] is False
    assert body["features"]["tutor.message"]["daily"]["limit"] == 100


def test_a_crash_between_activate_and_marking_the_payment_paid_does_not_double_credit():
    """Reproduces the exact crash window Fix Round 1 closes.

    `activate()` used to commit its own Subscription write, separately from
    and before `handle_callback` committed `payment.status = "paid"`. A
    process dying in between -- a kill, a DB failover, a deploy -- left a
    durable, active Subscription behind while the Payment stayed "pending"
    forever from the database's point of view. The retried callback then did
    NOT short-circuit on `status == "paid"` (it was never set), called
    `verify()` again, and -- paid verdict, amount matches -- called
    `activate()` a second time, extending the very Subscription its first,
    crashed run had just created.

    This is built by calling `BillingService.activate()` directly and then
    closing the session WITHOUT an explicit commit -- exactly what a crash
    right there would leave behind:
      - Against the pre-fix code, `activate()` commits internally, so this
        step alone durably persists the Subscription (payment.status is
        never touched by activate(), so it stays "pending").
      - Against the fixed code, `activate()` no longer commits on its own,
        so this same step leaves nothing durable at all -- closing the
        session rolls the uncommitted INSERT back. There is no longer any
        way to reach this half-applied state through normal operation,
        which is the point of the fix.

    The assertions therefore check the OUTCOME after replaying the callback,
    not a pre-captured "first_end" (which may or may not exist depending on
    which of the two behaviors above actually happened): exactly one
    Subscription must exist, and it must reflect exactly one activation's
    worth of `duration_days` -- not two.
    """
    from backend.app.services.billing.billing_service import BillingService

    auth = _auth()
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    payment_id = res.json()["payment_id"]

    db = _Session()
    payment = db.get(Payment, payment_id)
    ref = payment.gateway_ref
    user_id = payment.user_id
    started_at = datetime.utcnow()
    BillingService(db).activate(payment)
    db.close()  # no explicit commit -- simulates the process dying right here

    # The retried callback: the PSP retries, or the learner refreshes.
    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)

    db = _Session()
    subs = db.query(Subscription).filter_by(user_id=user_id).all()
    assert len(subs) == 1, "activate() ran twice for one payment"
    # One activation grants 30 days (pro1's duration_days); two would grant
    # ~60. A generous bound (31 days) rules out double-crediting without
    # hardcoding an exact timestamp this test doesn't control.
    assert subs[0].ends_at < started_at + timedelta(days=31)
    assert db.get(Payment, payment_id).status == "paid"
    db.close()


def test_a_pending_verdict_leaves_the_payment_pending_not_failed(monkeypatch):
    """ZarinpalGateway.verify() returns status="pending" on a transport
    failure (timeout, network error, malformed response) -- the charge may
    already have gone through, so "we don't know yet" must not read as a
    decline. MockGateway never returns "pending" on its own, so this drives
    a fake gateway that does, to prove `handle_callback` leaves the row
    `pending` (not `failed`) and activates nothing.
    """
    from backend.app.services.billing import gateways as gateways_module
    from backend.app.services.billing.gateways import Verdict

    auth = _auth()
    client.post("/api/app/billing/checkout",
                json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()

    class _PendingGateway:
        name = "mock"

        def verify(self, payment, params):
            return Verdict(status="pending", gateway_ref=ref, raw={"error": "timeout"})

    monkeypatch.setattr(gateways_module, "get_redirect_gateway",
                        lambda name: _PendingGateway())
    client.get("/api/app/billing/callback/mock",
               params={"result": "ok", "ref": ref}, follow_redirects=False)

    db = _Session()
    assert db.query(Payment).one().status == "pending"
    assert db.query(Subscription).count() == 0
    db.close()


def test_checkout_fails_cleanly_when_the_gateway_start_call_raises(monkeypatch):
    """Zarinpal's `start()` can raise broadly -- the same unguarded
    `.get("data")` shape assumption its `verify()` used to have -- and it can
    do so AFTER the Payment row already exists. `checkout()` must not 500:
    the row is marked `failed` with the error recorded (never deleted --
    Payment rows are financial records), and the client gets a clean 503.
    """
    from backend.app.services.billing import gateways as gateways_module

    class _BrokenStartGateway:
        name = "mock"

        def start(self, payment, callback_url):
            raise RuntimeError("no authority in response")

    monkeypatch.setattr(gateways_module, "get_redirect_gateway",
                        lambda name: _BrokenStartGateway())
    auth = _auth()
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    assert res.status_code == 503

    db = _Session()
    pay = db.query(Payment).one()
    assert pay.status == "failed"
    assert "no authority" in pay.raw.get("error", "")
    db.close()


# ---- PAYMENT_GATEWAY=mock is the one fail-OPEN default on the branch ------
# Zarinpal refuses to even construct without a merchant id (fails closed);
# mock has no such guard and activates subscriptions for free. A deployment
# that forgets the env var must not find out silently.
def test_startup_warns_loudly_when_payment_gateway_is_mock(caplog):
    import logging
    import backend.app.main as main
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    original = settings.PAYMENT_GATEWAY
    settings.PAYMENT_GATEWAY = "mock"
    try:
        probe = FastAPI(lifespan=main.lifespan)
        with caplog.at_level(logging.WARNING, logger="billing"):
            with TestClient(probe):
                pass  # entering/exiting runs lifespan(), same as
                      # test_attachment_sweep.py's startup probe pattern
        assert any("PAYMENT_GATEWAY=mock" in r.message for r in caplog.records)
    finally:
        settings.PAYMENT_GATEWAY = original


def test_startup_is_quiet_when_payment_gateway_is_not_mock(caplog):
    """The warning must be specific to `mock`, not a blanket "payments are
    configured" notice on every boot -- a real deployment with a gateway
    actually set should not have to filter noise out of its logs."""
    import logging
    import backend.app.main as main
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    original = settings.PAYMENT_GATEWAY
    settings.PAYMENT_GATEWAY = "zarinpal"
    try:
        probe = FastAPI(lifespan=main.lifespan)
        with caplog.at_level(logging.WARNING, logger="billing"):
            with TestClient(probe):
                pass
        assert not any("PAYMENT_GATEWAY=mock" in r.message for r in caplog.records)
    finally:
        settings.PAYMENT_GATEWAY = original


def _plan_lots(db):
    return db.query(CreditLot).filter_by(source="plan").order_by(CreditLot.ref).all()


def test_new_subscription_gets_one_plan_lot():
    _buy(_auth(), "bam1")
    db = _Session()
    sub = db.query(Subscription).one()
    assert sub.period_credits_snapshot == 150
    [lot] = _plan_lots(db)
    assert (lot.amount, lot.remaining, lot.expires_at, lot.subscription_id) == \
        (150, 150, sub.ends_at, sub.id)
    assert lot.ref == f"plan:{sub.id}:1"
    db.close()


def test_six_month_plan_gets_all_bamboo_upfront():
    _buy(_auth(), "bam6")
    db = _Session()
    [lot] = _plan_lots(db)
    assert lot.amount == 2400
    db.close()


def test_early_web_renewal_adds_second_lot_old_keeps_its_expiry():
    auth = _auth()
    _buy(auth, "bam1")
    db = _Session()
    sub = db.query(Subscription).one()
    sub.starts_at -= timedelta(days=5)
    sub.ends_at -= timedelta(days=5)
    old_end = sub.ends_at
    for lot in _plan_lots(db):
        lot.expires_at = old_end
    db.commit()
    db.close()
    _buy(auth, "bam1")
    db = _Session()
    sub = db.query(Subscription).one()
    lots = _plan_lots(db)
    assert [l.ref for l in lots] == [f"plan:{sub.id}:1", f"plan:{sub.id}:2"]
    assert lots[0].expires_at == old_end
    assert lots[1].expires_at == sub.ends_at > old_end
    db.close()


def test_plan_switch_keeps_old_lot_until_its_expiry():
    auth = _auth()
    _buy(auth, "bam1")
    _buy(auth, "bam6")
    db = _Session()
    old = db.query(Subscription).filter_by(plan_key_snapshot="bamboo-1m").one()
    new = db.query(Subscription).filter_by(plan_key_snapshot="bamboo-6m").one()
    assert (old.status, new.status) == ("expired", "active")
    lots = {l.subscription_id: l for l in _plan_lots(db)}
    assert lots[old.id].remaining == 150 and lots[old.id].expires_at == old.ends_at
    assert lots[new.id].amount == 2400
    db.close()


def test_legacy_plan_creates_no_lot():
    _buy(_auth())
    db = _Session()
    assert db.query(Subscription).one().period_credits_snapshot is None
    assert db.query(CreditLot).count() == 0
    db.close()


def test_legacy_sub_converted_on_renewal_gets_one_period_of_bamboo():
    auth = _auth()
    _buy(auth, "pro1")
    db = _Session()
    sub = db.query(Subscription).one()
    sub.plan_key_snapshot = "bamboo-1m"       # same plan key as the renewal
    sub.plan_id = "bam1"
    sub.starts_at -= timedelta(days=50)
    sub.ends_at -= timedelta(days=20)
    db.commit()
    db.close()
    _buy(auth, "bam1")
    db = _Session()
    sub = db.query(Subscription).one()
    assert sub.period_credits_snapshot == 150
    [lot] = _plan_lots(db)
    assert (lot.amount, lot.remaining, lot.expires_at) == (150, 150, sub.ends_at)
    db.close()


def test_plans_expose_period_credits_and_featured():
    # Create a plan with period_credits and is_featured set
    db = _Session()
    db.add(Plan(id="featured1", key="featured-test", title_fa="تست فیچر",
                is_free=False, price_rials=1_000_000, duration_days=30,
                limits={}, period_credits=400, is_featured=True))
    db.commit()
    db.close()

    # Verify the plan is exposed in /plans with both fields
    body = client.get("/api/app/billing/plans", params={"channel": "web"},
                      headers=_auth()).json()
    featured_plans = [p for p in body["plans"] if p["key"] == "featured-test"]
    assert len(featured_plans) == 1
    plan = featured_plans[0]
    assert plan["period_credits"] == 400
    assert plan["is_featured"] is True


def test_plans_expose_is_featured_false_for_null():
    # Plans without is_featured set should expose False
    db = _Session()
    db.add(Plan(id="nullfeat1", key="null-featured-test", title_fa="نال",
                is_free=False, price_rials=500_000, duration_days=30,
                limits={}, period_credits=100, is_featured=None))
    db.commit()
    db.close()

    body = client.get("/api/app/billing/plans", params={"channel": "web"},
                      headers=_auth()).json()
    null_featured_plans = [p for p in body["plans"] if p["key"] == "null-featured-test"]
    assert len(null_featured_plans) == 1
    plan = null_featured_plans[0]
    assert plan["is_featured"] is False


# ---- two settles of one learner (audit 2026-10-27, A3) --------------------
def _pending_payment(db, user_id, plan_id="pro1") -> Payment:
    payment = Payment(user_id=user_id, plan_id=plan_id, amount_rials=500_000,
                      gateway="mock", status="pending")
    db.add(payment)
    db.commit()
    return payment


def test_a_settle_extends_from_the_end_another_settle_just_committed():
    """The interleaving the per-learner lock serialises: this session has
    already read the subscription when a second purchase commits an
    extension. Extending from the stale end would charge for two months and
    deliver one."""
    from backend.app.services.billing.billing_service import BillingService
    auth = _auth()
    _buy(auth)
    setup = _Session()
    user_id = setup.query(Subscription).one().user_id
    theirs_id = _pending_payment(setup, user_id).id
    mine_id = _pending_payment(setup, user_id).id
    setup.close()
    a = _Session()
    mine = a.get(Payment, mine_id)
    seen = a.query(Subscription).one()                  # A has read end X (and
    end_x = seen.ends_at                                # holds it, as a racer would)
    b = _Session()
    BillingService(b).settle(b.get(Payment, theirs_id))  # B commits X + 30
    b.commit()
    end_after_b = b.query(Subscription).one().ends_at
    b.close()
    BillingService(a).settle(mine)                      # A must extend X + 30
    a.commit()
    assert end_after_b == end_x + timedelta(days=30)
    assert a.query(Subscription).one().ends_at == end_after_b + timedelta(days=30)
    a.close()


def test_settle_takes_the_learner_lock_before_reading_the_subscription(monkeypatch):
    from backend.app.repositories.billing_repository import BillingRepository
    from backend.app.services.billing.billing_service import BillingService
    calls = []
    real_lock, real_active = BillingRepository.lock_user, BillingRepository.active_subscription
    monkeypatch.setattr(BillingRepository, "lock_user",
                        lambda self, uid: (calls.append("lock"), real_lock(self, uid))[1])
    monkeypatch.setattr(BillingRepository, "active_subscription",
                        lambda self, *a, **k: (calls.append("read"), real_active(self, *a, **k))[1])
    auth = _auth()
    client.get("/api/auth/me", headers=auth)
    db = _Session()
    user_id = db.execute(text("SELECT id FROM users LIMIT 1")).scalar_one()
    BillingService(db).settle(_pending_payment(db, user_id))
    db.close()
    assert calls[:2] == ["lock", "read"]



def test_a_pending_mock_order_cannot_be_completed_once_the_mock_is_off(monkeypatch):
    """The mock believes the query string. Switching it off must close the
    callback too, or an order left pending from before is a free plan for
    anyone who adds `?result=ok` (audit 2026-10-27, D4)."""
    auth = _auth()
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    assert res.status_code == 200
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", False)
    res = client.get("/api/app/billing/callback/mock",
                     params={"result": "ok", "ref": ref}, follow_redirects=False)
    assert res.status_code == 503
    db = _Session()
    assert db.query(Payment).one().status == "pending"
    assert db.query(Subscription).count() == 0
    db.close()


def test_the_payment_is_locked_only_after_the_gateway_has_answered(monkeypatch):
    """Zarinpal's verify is an HTTP round-trip of up to 20s: the row lock is
    taken after it, and a callback that lost the race to settle sees "paid"
    once it holds the lock (audit 2026-10-27, C5)."""
    from backend.app.repositories.billing_repository import BillingRepository
    from backend.app.services.billing.gateways import MockGateway
    events = []
    real_lock = BillingRepository.payment_by_ref_for_update
    monkeypatch.setattr(BillingRepository, "payment_by_ref_for_update",
                        lambda self, g, r: (events.append("lock"), real_lock(self, g, r))[1])
    real_verify = MockGateway.verify
    monkeypatch.setattr(MockGateway, "verify",
                        lambda self, p, params: (events.append("gateway"),
                                                 real_verify(self, p, params))[1])
    _buy(_auth())
    assert events[:2] == ["gateway", "lock"]


def test_a_callback_that_settles_second_does_not_buy_a_second_month(monkeypatch):
    """Both callbacks got a verdict before either held the lock; the second
    re-reads the settled row under the lock and stops there."""
    from backend.app.services.billing.billing_service import BillingService
    from backend.app.services.billing.gateways import MockGateway
    auth = _auth()
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": "web"}, headers=auth)
    assert res.status_code == 200
    db = _Session()
    ref = db.query(Payment).one().gateway_ref
    db.close()
    real_verify = MockGateway.verify

    def _verify_while_the_other_callback_settles(self, payment, params):
        verdict = real_verify(self, payment, params)
        monkeypatch.setattr(MockGateway, "verify", real_verify)
        other = _Session()
        BillingService(other).handle_callback("mock", {"result": "ok", "ref": ref})
        other.close()
        return verdict

    monkeypatch.setattr(MockGateway, "verify", _verify_while_the_other_callback_settles)
    db = _Session()
    BillingService(db).handle_callback("mock", {"result": "ok", "ref": ref})
    db.close()
    db = _Session()
    [sub] = db.query(Subscription).all()
    assert (sub.ends_at - sub.starts_at).days == 30
    db.close()


@pytest.mark.parametrize("channel", ["x" * 17, "web; drop", "WEB"])
def test_a_malformed_checkout_channel_is_refused_not_a_database_error(channel):
    """`payments.channel` is String(16); on PostgreSQL a longer value was a
    500 from the insert (audit 2026-10-27, H3)."""
    res = client.post("/api/app/billing/checkout",
                      json={"plan_id": "pro1", "channel": channel}, headers=_auth())
    assert res.status_code == 400
