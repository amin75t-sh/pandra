#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The panel's posture on billing: who may write what, and what never leaks.

Every rule here is one an accident would otherwise cost real money or real
access — a deleted plan orphaning its subscribers, a typo'd key silently
removing a feature, an archived free plan locking every unpaid learner out,
a raw gateway response walking out through CSV export.
"""
import asyncio
import re
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from backend.app.admin import build_admin
from backend.app.admin.views import build_views
from backend.app.config import settings
from backend.app.database import Base
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditBalance, CreditLedgerEntry, CreditPack, FeatureCreditPrice,
    Plan, Payment, Subscription, UsageCounter)
from backend.app.services.billing.credit_service import CreditService
import backend.app.models.tutor  # noqa: F401  register the rest of the metadata
import backend.app.models.progress  # noqa: F401
import backend.app.models.roadmaps  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.account  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.daily_challenge  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401

PASSWORD = "staff-password-for-tests"
ADMIN_PHONE = "+989121112233"
LEARNER_PHONE = "+989124445566"

# A distinctive marker planted in a seeded Payment.raw, so the "raw never
# leaks" check proves something about actual row content, not just an absent
# column name that would also be absent from an empty table.
RAW_MARKER = "gateway-secret-should-never-render-xyz123"

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _all_views():
    found = []
    for entry in build_views():
        found.extend(getattr(entry, "views", [entry]))
    return found


def _view_for(model):
    for v in _all_views():
        if getattr(v, "model", None) is model:
            return v
    raise AssertionError(f"no admin view registered for {model.__name__}")


def _request(role=None) -> Request:
    """A bare request as the auth provider would leave it for `role`.

    Defaults to `owner` — the full access every admin had before RBAC — so these
    tests keep asserting what each view structurally allows. A write the view
    forbids (deleting a plan, editing a payment) stays forbidden even for owner.
    """
    from backend.app.admin.roles import Role

    req = Request({"type": "http", "method": "GET", "path": "/admin",
                   "headers": [], "query_string": b""})
    req.state.admin_role = Role.OWNER if role is None else role
    return req


def test_all_four_billing_models_have_a_view():
    for model in (Plan, Subscription, Payment, UsageCounter):
        assert _view_for(model) is not None


def test_plans_are_creatable_and_editable():
    view = _view_for(Plan)
    assert view.can_create(_request()) is True
    assert view.can_edit(_request()) is True


def test_plans_cannot_be_deleted():
    """Deleting a plan with live subscribers orphans their plan_id; archiving
    is the reversible form of the same intent."""
    assert _view_for(Plan).can_delete(_request()) is False


def test_payments_are_read_only():
    view = _view_for(Payment)
    assert view.can_create(_request()) is False
    assert view.can_edit(_request()) is False
    assert view.can_delete(_request()) is False


def test_usage_counters_are_read_only():
    assert _view_for(UsageCounter).can_edit(_request()) is False


def test_subscriptions_can_be_granted_but_not_deleted():
    view = _view_for(Subscription)
    assert view.can_create(_request()) is True
    assert view.can_delete(_request()) is False


def test_support_grants_subscriptions_but_cannot_author_plans():
    """Support answers billing tickets; pricing is the owner's call."""
    from backend.app.admin.roles import Role

    assert _view_for(Subscription).can_create(_request(Role.SUPPORT)) is True
    assert _view_for(Plan).can_edit(_request(Role.SUPPORT)) is False
    assert _view_for(Subscription).can_create(_request(Role.QUALITY)) is False


def test_subscription_snapshot_fields_are_excluded_from_edit():
    """The three `*_snapshot` columns are filled once, at purchase, from
    whatever the plan looked like at that moment. A hand-typed snapshot would
    silently become the learner's entitlement — editing `limits_snapshot` in
    the panel is indistinguishable, to `entitlement_service`, from having
    actually paid for those caps."""
    view = _view_for(Subscription)
    assert {"plan_key_snapshot", "price_rials_snapshot", "limits_snapshot",
            "period_credits_snapshot"} <= set(view.exclude_fields_from_edit)


def test_the_raw_gateway_response_never_leaves_the_panel():
    """Same posture as code_hash and token_hash: excluded from list, detail AND
    export, not merely left off the list columns."""
    view = _view_for(Payment)
    for surface in ("exclude_fields_from_list", "exclude_fields_from_detail",
                    "exclude_fields_from_export"):
        assert "raw" in getattr(view, surface, []), surface


def test_a_plan_with_an_unknown_limit_key_is_rejected():
    view = _view_for(Plan)
    with pytest.raises(Exception):
        view.validate_limits({"tutor.mesage": {"daily": 1, "monthly": 1}})


def test_a_plan_with_a_negative_cap_is_rejected():
    view = _view_for(Plan)
    with pytest.raises(Exception):
        view.validate_limits({"tutor.message": {"daily": -1, "monthly": 1}})


def test_a_null_cap_is_accepted_because_null_means_unlimited():
    _view_for(Plan).validate_limits({"tutor.message": {"daily": None, "monthly": None}})


def test_an_empty_limits_map_is_accepted_because_it_means_everything_locked():
    _view_for(Plan).validate_limits({})


def test_a_plan_with_a_non_integer_cap_is_rejected():
    view = _view_for(Plan)
    with pytest.raises(Exception):
        view.validate_limits({"tutor.message": {"daily": "1", "monthly": 1}})


def test_a_plan_with_a_boolean_cap_is_rejected():
    """`isinstance(True, int)` is `True` in Python, so the `isinstance(value,
    int)` check alone would silently accept a checkbox-shaped cap; the guard
    explicitly excludes `bool` before that check."""
    view = _view_for(Plan)
    with pytest.raises(Exception):
        view.validate_limits({"tutor.message": {"daily": True, "monthly": 1}})


def test_a_non_dict_limits_payload_is_rejected():
    """Only the JSON-parse failure path was covered before; a syntactically
    valid JSON value that isn't an object (a list) must also be rejected."""
    view = _view_for(Plan)
    with pytest.raises(Exception):
        view.validate_limits(["tutor.message"])


def test_the_free_plan_cannot_be_archived_through_the_panel():
    """A learner with no subscription reads the live `is_free` row directly —
    there is no snapshot to fall back to — so archiving it would lock every
    unpaid learner out of the app with no way to undo it by re-editing."""
    view = _view_for(Plan)
    with pytest.raises(Exception):
        asyncio.run(view.validate(_request(), {
            "limits": {}, "is_free": True, "is_archived": True,
        }))


def test_a_non_free_plan_can_still_be_archived():
    """The guard targets `is_free`, not archiving in general."""
    view = _view_for(Plan)
    # Should not raise.
    asyncio.run(view.validate(_request(), {
        "limits": {}, "is_free": False, "is_archived": True,
    }))


def test_bamboo_packs_are_authored_but_never_deleted():
    view = _view_for(CreditPack)
    assert view.can_create(_request()) is True
    assert view.can_delete(_request()) is False


def test_a_pack_sku_must_start_with_bamboo_and_name_a_known_store():
    errors = _view_for(CreditPack).pack_errors
    for sku in ("bamboo20", "bamboo100", "bamboo300", "bamboo_50"):
        assert errors({"credits": 20, "price_rials": 1000,
                       "gateway_skus": {"bazaar": sku, "myket": sku}}) == {}, sku
    # Not a bamboo SKU, or not a shape the app's purchase link accepts.
    for sku in ("1month", "bamboo", "trial_subscription", "bamboo۲۰", "bamboo 20",
                "bamboo20\n", "bamboo/20", "bamboo" + "0" * 123, 20):
        res = errors({"credits": 20, "price_rials": 1000, "gateway_skus": {"myket": sku}})
        assert "gateway_skus" in res, sku
    assert "bamboo" in errors({"credits": 20, "price_rials": 1000,
                               "gateway_skus": {"myket": "1month"}})["gateway_skus"]
    assert errors({"credits": 20, "price_rials": 1000,
                   "gateway_skus": {"myket": "bamboo" + "0" * 122}}) == {}
    assert "gateway_skus" in errors({"credits": 20, "price_rials": 1000,
                                     "gateway_skus": {"googleplay": "bamboo20"}})
    assert "credits" in errors({"credits": 0, "price_rials": 1000, "gateway_skus": {}})
    assert "price_rials" in errors({"credits": 5, "price_rials": 0, "gateway_skus": {}})


def test_a_bamboo_price_needs_a_registered_feature_and_a_positive_amount():
    errors = _view_for(FeatureCreditPrice).price_errors
    assert errors({"feature_key": "tutor.message", "credits": 1}) == {}
    assert "feature_key" in errors({"feature_key": "tutor.mesage", "credits": 1})
    assert "credits" in errors({"feature_key": "tutor.message", "credits": 0})


def test_the_panel_refuses_a_bamboo_price_on_a_check_only_feature():
    errors = _view_for(FeatureCreditPrice).price_errors
    result = errors({"feature_key": "daily_challenge", "credits": 1})
    assert "feature_key" in result
    assert "چالش روزانه" in result["feature_key"]


def test_bamboo_balances_are_read_only_and_the_ledger_only_takes_grants():
    assert _view_for(CreditBalance).can_edit(_request()) is False
    ledger = _view_for(CreditLedgerEntry)
    assert ledger.can_create(_request()) is True
    assert ledger.can_edit(_request()) is False
    assert ledger.can_delete(_request()) is False


def test_support_grants_bamboo_but_cannot_price_it():
    from backend.app.admin.roles import Role

    assert _view_for(CreditLedgerEntry).can_create(_request(Role.SUPPORT)) is True
    assert _view_for(CreditPack).can_edit(_request(Role.SUPPORT)) is False


# ---- rendered through a booted panel ---------------------------------------
# The converter's per-model field mapping only executes at render time, and
# `UsageCounter` has a composite primary key (user_id, feature_key, day) — the
# first such key among this panel's views — so `can_edit() is False` passing
# proves nothing about whether its list page actually renders. Each model is
# therefore seeded with one row, not left as an empty table, so the row-level
# serialization path (composite PK included) actually runs.
@pytest.fixture
def panel():
    original = (settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD,
                settings.ADMIN_PANEL_SECRET)
    settings.ADMIN_PANEL_ENABLED = True
    settings.ADMIN_PANEL_PASSWORD = PASSWORD
    settings.ADMIN_PANEL_SECRET = "test-secret-key-0123456789abcdef"

    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    # `owner`: a role-less admin reads nothing since RBAC (backend/app/admin/roles.py),
    # and these tests exercise the billing views, not the role matrix.
    db.add(User(phone=ADMIN_PHONE, display_name="مدیر تست", is_admin=True,
                admin_role="owner"))
    learner = User(phone=LEARNER_PHONE, display_name="دانش‌آموز", is_admin=False)
    db.add(learner)
    db.flush()

    plan = Plan(key="free", title_fa="رایگان", is_free=True, is_archived=False,
                price_rials=0, duration_days=30, sort_order=0,
                limits={}, gateway_skus={})
    db.add(plan)
    db.flush()

    db.add(Subscription(
        user_id=learner.id, plan_id=plan.id, status="active",
        starts_at=datetime.now(timezone.utc),
        ends_at=datetime.now(timezone.utc) + timedelta(days=30),
        source="grant", plan_key_snapshot=plan.key,
        price_rials_snapshot=plan.price_rials, limits_snapshot={}))
    db.add(Payment(
        user_id=learner.id, plan_id=plan.id, amount_rials=100000,
        gateway="zarinpal", gateway_ref="ref-1", channel="web",
        status="verified", raw={"marker": RAW_MARKER}))
    db.add(UsageCounter(
        user_id=learner.id, feature_key="tutor.message", day=date.today(), count=1))
    db.commit()
    db.close()

    app = FastAPI()
    build_admin(_TestSession).mount_to(app)
    yield TestClient(app)

    (settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD,
     settings.ADMIN_PANEL_SECRET) = original


def _login(client):
    page = client.get("/admin/login")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    return client.post("/admin/login",
                       data={"username": ADMIN_PHONE, "password": PASSWORD,
                             "csrftoken": token},
                       follow_redirects=False)


@pytest.mark.parametrize("slug", ["plan", "subscription", "payment", "usage-counter",
                                  "credit-pack", "feature-credit-price",
                                  "credit-balance", "credit-ledger-entry"])
def test_every_billing_list_page_renders(panel, slug):
    _login(panel)
    assert panel.get(f"/admin/{slug}/list").status_code == 200


def test_raw_is_absent_from_the_rendered_payment_list(panel):
    """The exclusion lists are asserted above; this checks they took effect,
    the same pairing test_admin_panel.py uses for code_hash and token_hash —
    against a row that actually carries a `raw` value, not an empty table."""
    _login(panel)
    text = panel.get("/admin/payment/list").text
    assert "raw" not in text
    assert RAW_MARKER not in text


def test_creating_a_subscription_through_the_panel_snapshots_the_plans_limits(panel):
    """The bug this closes: starlette_admin tracks the create-form's field
    exclusions separately from the edit-form's (`exclude_fields_from_create`
    vs. `exclude_fields_from_edit`), and only the latter was set. Without the
    former, the three snapshot columns were hand-typed, unvalidated fields on
    the create form — `PlanView.validate_limits` never runs there — and left
    blank they fell to the model's `default=dict`, hard-locking every
    feature for a subscription an admin just granted as a reward.
    `SubscriptionView.before_create` must fill all three from the plan
    actually selected, the same as a real purchase would."""
    _login(panel)
    db = _TestSession()
    pro = Plan(key="pro", title_fa="حرفه‌ای", is_free=False, is_archived=False,
              price_rials=990000, duration_days=30, sort_order=1,
              limits={"tutor.message": {"daily": 20, "monthly": 400}},
              gateway_skus={})
    db.add(pro)
    learner = db.query(User).filter_by(phone=LEARNER_PHONE).first()
    db.commit()
    plan_id = pro.id
    user_id = learner.id
    db.close()

    create_page = panel.get("/admin/subscription/create")
    assert create_page.status_code == 200
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', create_page.text).group(1)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    response = panel.post("/admin/subscription/create", data={
        "csrftoken": token,
        "user_id": user_id,
        "plan_id": plan_id,
        "status": "active",
        "starts_at": now.isoformat(),
        "ends_at": (now + timedelta(days=30)).isoformat(),
        "source": "grant",
    }, follow_redirects=False)
    assert response.status_code in (200, 302, 303), response.text

    db = _TestSession()
    created = db.query(Subscription).filter_by(user_id=user_id, plan_id=plan_id).one()
    assert created.limits_snapshot == {"tutor.message": {"daily": 20, "monthly": 400}}
    assert created.plan_key_snapshot == "pro"
    assert created.price_rials_snapshot == 990000
    db.close()


def _grant_bamboo_subscription(panel):
    _login(panel)
    db = _TestSession()
    pro = Plan(key="bamboo", title_fa="بامبو", is_free=False, is_archived=False,
               price_rials=990000, duration_days=30, sort_order=1, limits={},
               gateway_skus={}, period_credits=150)
    db.add(pro)
    learner = db.query(User).filter_by(phone=LEARNER_PHONE).first()
    db.commit()
    plan_id, user_id = pro.id, learner.id
    db.close()
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"',
                      panel.get("/admin/subscription/create").text).group(1)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    response = panel.post("/admin/subscription/create", data={
        "csrftoken": token, "user_id": user_id, "plan_id": plan_id,
        "status": "active", "starts_at": now.isoformat(),
        "ends_at": (now + timedelta(days=30)).isoformat(), "source": "grant",
    }, follow_redirects=False)
    assert response.status_code in (200, 302, 303), response.text
    return user_id, plan_id, now


def test_admin_created_subscription_gets_lot(panel):
    from backend.app.models.billing import CreditLot
    user_id, plan_id, _ = _grant_bamboo_subscription(panel)
    db = _TestSession()
    sub = db.query(Subscription).filter_by(user_id=user_id, plan_id=plan_id).one()
    assert sub.period_credits_snapshot == 150
    [lot] = db.query(CreditLot).filter_by(source="plan").all()
    assert (lot.amount, lot.subscription_id, lot.ref) == (150, sub.id, f"plan:{sub.id}:1")
    db.close()


def test_admin_extending_a_subscription_adds_the_new_period_lot(panel):
    from backend.app.models.billing import CreditLot
    user_id, plan_id, now = _grant_bamboo_subscription(panel)
    db = _TestSession()
    sub_id = db.query(Subscription).filter_by(user_id=user_id, plan_id=plan_id).one().id
    db.close()
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"',
                      panel.get("/admin/subscription/edit", params={"pk": sub_id}).text).group(1)
    response = panel.post("/admin/subscription/edit", params={"pk": sub_id}, data={
        "csrftoken": token, "user_id": user_id, "plan_id": plan_id,
        "status": "active", "starts_at": now.isoformat(),
        "ends_at": (now + timedelta(days=60)).isoformat(), "source": "grant",
    }, follow_redirects=False)
    assert response.status_code in (200, 302, 303), response.text
    db = _TestSession()
    refs = sorted(l.ref for l in db.query(CreditLot).filter_by(source="plan"))
    assert refs == [f"plan:{sub_id}:1", f"plan:{sub_id}:2"]
    db.close()


def test_granting_a_subscription_to_an_unknown_plan_id_is_refused(panel):
    """Without this, an admin who mistypes/loses a plan reference would get a
    Subscription silently hard-locked on every feature instead of an error."""
    _login(panel)
    create_page = panel.get("/admin/subscription/create")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', create_page.text).group(1)
    db = _TestSession()
    learner = db.query(User).filter_by(phone=LEARNER_PHONE).first()
    user_id = learner.id
    db.close()

    now = datetime.now(timezone.utc).replace(microsecond=0)
    response = panel.post("/admin/subscription/create", data={
        "csrftoken": token,
        "user_id": user_id,
        "plan_id": "does-not-exist",
        "status": "active",
        "starts_at": now.isoformat(),
        "ends_at": (now + timedelta(days=30)).isoformat(),
        "source": "grant",
    }, follow_redirects=False)
    assert response.status_code == 422


def test_editing_the_free_plan_while_unchecking_is_free_and_archiving_is_refused(panel):
    """`validate()` runs before the row is loaded, so it can only compare the
    *submitted* is_free against the submitted is_archived: a staff member who
    unchecks "free" and checks "archived" in the same submit reaches exactly
    the forbidden end state (no live free plan) without ever tripping that
    check. `PlanView.edit()` closes this by loading the row first and
    checking its persisted is_free."""
    _login(panel)
    db = _TestSession()
    plan = db.query(Plan).filter_by(key="free").first()
    plan_id = plan.id
    db.close()

    edit_page = panel.get("/admin/plan/edit", params={"pk": plan_id})
    assert edit_page.status_code == 200
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', edit_page.text).group(1)

    response = panel.post("/admin/plan/edit", params={"pk": plan_id}, data={
        "csrftoken": token,
        "key": "free",
        "title_fa": "رایگان",
        "price_rials": "0",
        "duration_days": "30",
        "sort_order": "0",
        "limits": "{}",
        "gateway_skus": "{}",
        "is_archived": "on",
        # is_free intentionally omitted: an unchecked checkbox is simply
        # absent from form data, which is exactly the bypass being closed.
    }, follow_redirects=False)

    assert response.status_code == 422
    assert "پلن رایگان را نمی‌توان بایگانی کرد" in response.text

    db = _TestSession()
    reloaded = db.query(Plan).filter_by(key="free").first()
    assert reloaded.is_free is True
    assert reloaded.is_archived is False
    db.close()


def test_a_bamboo_grant_through_the_panel_lands_in_the_ledger_and_the_balance(panel):
    _login(panel)
    db = _TestSession()
    user_id = db.query(User).filter_by(phone=LEARNER_PHONE).first().id
    db.close()

    page = panel.get("/admin/credit-ledger-entry/create")
    assert page.status_code == 200
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    response = panel.post("/admin/credit-ledger-entry/create", data={
        "csrftoken": token, "user_id": user_id, "delta": "7", "note": "جبران خطا",
    }, follow_redirects=False)
    assert response.status_code in (200, 302, 303), response.text

    db = _TestSession()
    entry = db.query(CreditLedgerEntry).filter_by(user_id=user_id).one()
    assert (entry.kind, entry.delta, entry.note) == ("grant", 7, "جبران خطا")
    assert CreditService(db).balance(user_id) == 7
    db.close()


def test_a_panel_grant_cannot_overdraw(panel):
    _login(panel)
    db = _TestSession()
    user_id = db.query(User).filter_by(phone=LEARNER_PHONE).first().id
    db.close()
    page = panel.get("/admin/credit-ledger-entry/create")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    panel.post("/admin/credit-ledger-entry/create", data={
        "csrftoken": token, "user_id": user_id, "delta": "-3", "note": "کسر",
    }, follow_redirects=False)
    db = _TestSession()
    assert db.query(CreditLedgerEntry).count() == 0
    db.close()


def test_a_plan_store_sku_must_be_a_valid_plan_sku_for_a_known_store():
    from starlette_admin.exceptions import FormValidationError
    view = _view_for(Plan)

    def check(skus):
        try:
            asyncio.run(view.validate(_request(), {"limits": {}, "gateway_skus": skus}))
        except FormValidationError as exc:
            return exc.errors
        return {}

    assert check({"myket": "1month", "bazaar": "6month"}) == {}
    assert check({}) == {} and check(None) == {} and check('{"myket": "1year"}') == {}
    for sku in ("bamboo20", "trial_subscription", "", "has space", "x" * 129, 5, None):
        assert "gateway_skus" in check({"bazaar": sku}), sku
    assert "gateway_skus" in check({"googleplay": "1month"})
    assert "gateway_skus" in check(["1month"])
    assert "gateway_skus" in check("{not json")
    assert re.search(r"[\u0600-\u06FF]", check({"myket": "bamboo20"})["gateway_skus"])


def test_sku_and_limits_errors_are_reported_together():
    from starlette_admin.exceptions import FormValidationError
    view = _view_for(Plan)
    with pytest.raises(FormValidationError) as exc:
        asyncio.run(view.validate(_request(), {
            "limits": {"nope.key": {"daily": 1}}, "gateway_skus": {"myket": "bamboo20"}}))
    assert set(exc.value.errors) >= {"gateway_skus", "limits"}


# --- bamboo plans -----------------------------------------------------------

def _plan_errors(data, *, prices=("tutor.message",)):
    """Run `PlanView.validate` against a fresh DB holding bamboo prices for
    `prices`, returning the field errors it raised (or {})."""
    from starlette_admin.exceptions import FormValidationError

    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    for key in prices:
        db.add(FeatureCreditPrice(feature_key=key, credits=1))
    db.commit()
    req = _request()
    req.state.session = db
    try:
        asyncio.run(_view_for(Plan).validate(req, data))
        return {}
    except FormValidationError as exc:
        return exc.errors
    finally:
        db.close()


def test_welcome_credits_only_on_free_plan():
    base = {"limits": {}, "welcome_credits": 5}
    errors = _plan_errors({**base, "is_free": False})
    assert errors["welcome_credits"] == "اعتبار خوش‌آمد فقط برای پلن رایگان است."
    assert _plan_errors({**base, "is_free": True}) == {}
    assert _plan_errors({**base, "is_free": False, "welcome_credits": ""}) == {}
    assert _plan_errors({**base, "is_free": False, "welcome_credits": "0"}) == {}
    assert "welcome_credits" in _plan_errors({**base, "is_free": True, "welcome_credits": -1})
    assert "period_credits" in _plan_errors(
        {"limits": {}, "is_free": True, "period_credits": "-3"})
    assert "period_credits" in _plan_errors(
        {"limits": {}, "is_free": True, "period_credits": "abc"})


def test_bamboo_plan_with_unpriced_open_gate_is_refused():
    errors = _plan_errors({
        "limits": '{"tutor.message": {"daily": 5}, "tutor.image_read": {}}',
        "period_credits": "50"})
    assert errors["limits"] == (
        "«خواندن تصویر» در این پلن باز است ولی قیمت بامبویی ندارد؛ "
        "اول قیمتش را تعیین کنید.")


def test_bamboo_plan_with_priced_gates_saves():
    # priced gates, plus the daily challenge, which is free when unpriced
    assert _plan_errors({
        "limits": {"tutor.message": {}, "daily_challenge": {"daily": 1}},
        "period_credits": 50}) == {}
    # a legacy plan (no period_credits) is not asked for prices
    assert _plan_errors({"limits": {"tutor.image_read": {}}, "period_credits": ""}) == {}
    assert _plan_errors({"limits": {"tutor.image_read": {}}}) == {}


def test_staff_grant_creates_grant_lot(panel):
    from backend.app.models.billing import CreditLot

    _login(panel)
    db = _TestSession()
    user_id = db.query(User).filter_by(phone=LEARNER_PHONE).first().id
    db.close()
    page = panel.get("/admin/credit-ledger-entry/create")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    panel.post("/admin/credit-ledger-entry/create", data={
        "csrftoken": token, "user_id": user_id, "delta": "7", "note": "هدیه",
    }, follow_redirects=False)
    db = _TestSession()
    lot = db.query(CreditLot).filter_by(user_id=user_id).one()
    assert (lot.source, lot.amount, lot.remaining, lot.expires_at) == ("grant", 7, 7, None)
    db.close()


def test_lots_are_the_source_of_truth_and_balances_the_legacy_snapshot():
    from backend.app.models.billing import CreditLot

    lots = _view_for(CreditLot)
    assert lots.can_create(_request()) is False and lots.can_edit(_request()) is False
    assert lots.can_delete(_request()) is False
    assert set(lots.searchable_fields) == {"user_id", "ref"}
    assert lots.fields_default_sort == [("created_at", True)]
    assert "قدیمی" in _view_for(CreditBalance).menu_label
    assert lots.menu_label == "موجودی بامبو (به تفکیک بسته)"
    # Never mistaken for the packs that are sold.
    assert lots.menu_label != _view_for(CreditPack).menu_label
