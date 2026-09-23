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
from backend.app.models.billing import Plan, Payment, Subscription, UsageCounter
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


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/admin",
                    "headers": [], "query_string": b""})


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


# ---- rendered through a booted panel ---------------------------------------
# The converter's per-model field mapping only executes at render time, and
# `UsageCounter` has a composite primary key (user_id, feature_key, day) — the
# first such key among this panel's views — so `can_edit() is False` passing
# proves nothing about whether its list page actually renders.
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
    db.add(User(phone=ADMIN_PHONE, display_name="مدیر تست", is_admin=True))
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


@pytest.mark.parametrize("slug", ["plan", "subscription", "payment", "usage-counter"])
def test_every_billing_list_page_renders(panel, slug):
    _login(panel)
    assert panel.get(f"/admin/{slug}/list").status_code == 200


def test_raw_is_absent_from_the_rendered_payment_list(panel):
    """The exclusion lists are asserted above; this checks they took effect,
    the same pairing test_admin_panel.py uses for code_hash and token_hash."""
    _login(panel)
    assert "raw" not in panel.get("/admin/payment/list").text
