#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The panel's posture on discount codes.

A code is pricing configuration, so the owner writes it and `support` only
reads it. Redemptions are a financial record of what a code claimed: read-only.
A code is never deleted — a Payment and its redemptions still point at it —
`is_active` is the reversible way to stop one.
"""
import asyncio
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request
from starlette_admin.exceptions import FormValidationError

from backend.app.admin.roles import Role
from backend.app.admin.views import build_views
from backend.app.database import Base
from backend.app.models.billing import DiscountCode, DiscountRedemption
import backend.app.models.tutor  # noqa: F401  register the rest of the metadata
import backend.app.models.progress  # noqa: F401
import backend.app.models.roadmaps  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.account  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.daily_challenge  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401


_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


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
    forbids (deleting a code) stays forbidden even for owner.
    """
    from backend.app.admin.roles import Role

    req = Request({"type": "http", "method": "GET", "path": "/admin",
                   "headers": [], "query_string": b""})
    req.state.admin_role = Role.OWNER if role is None else role
    return req


def test_both_discount_views_are_registered():
    assert _view_for(DiscountCode) is not None
    assert _view_for(DiscountRedemption) is not None


def test_discount_codes_cannot_be_deleted():
    assert _view_for(DiscountCode).can_delete(_request()) is False


def test_support_reads_codes_but_cannot_author_them():
    view = _view_for(DiscountCode)
    assert view.can_create(_request(Role.SUPPORT)) is False


def test_redemptions_are_read_only():
    view = _view_for(DiscountRedemption)
    assert view.can_create(_request()) is False
    assert view.can_edit(_request()) is False
    assert view.can_delete(_request()) is False


@pytest.mark.parametrize("data,field", [
    ({"code": "ABC", "kind": "percent", "value": 10}, "code"),
    ({"code": "YALDA25", "kind": "percent", "value": 100}, "value"),
    ({"code": "YALDA25", "kind": "fixed", "value": 0}, "value"),
    ({"code": "YALDA25", "kind": "percent", "value": 10,
      "valid_from": "2026-12-05T00:00:00", "valid_to": "2026-12-04T00:00:00"}, "valid_to"),
    ({"code": "YALDA25", "kind": "percent", "value": 10,
      "max_uses_per_user": 0}, "max_uses_per_user"),
])
def test_discount_code_validation(data, field):
    req = _request()
    full = {"title_fa": "تست", "valid_from": "2026-12-04T00:00:00",
            "valid_to": "2026-12-05T00:00:00", "scope_plan_ids": [],
            "scope_credit_pack_ids": [], **data}
    with pytest.raises(FormValidationError) as exc:
        asyncio.run(_view_for(DiscountCode).validate(req, full))
    assert field in exc.value.errors


def _valid_code_data(**overrides):
    data = {"code": "YALDA25", "title_fa": "تست", "kind": "percent", "value": 10,
            "valid_from": "2026-12-04T00:00:00", "valid_to": "2026-12-05T00:00:00",
            "scope_plan_ids": [], "scope_credit_pack_ids": []}
    data.update(overrides)
    return data


def test_validate_persists_the_uppercased_trimmed_code():
    """The redeem path uppercases the learner's input and matches exactly, so a
    code saved lowercase or with whitespace could never be redeemed."""
    data = _valid_code_data(code="  yalda25 ")
    asyncio.run(_view_for(DiscountCode).validate(_request(), data))
    assert data["code"] == "YALDA25"


def _session():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    return _Session()


def test_creating_a_duplicate_code_is_a_form_error():
    db = _session()
    db.add(DiscountCode(id="existing", code="YALDA25", title_fa="یلدا",
                        kind="percent", value=10,
                        valid_from=datetime(2026, 12, 4), valid_to=datetime(2026, 12, 5)))
    db.commit()
    req = _request()
    req.state.session = db
    try:
        with pytest.raises(FormValidationError) as exc:
            asyncio.run(_view_for(DiscountCode).validate(req, _valid_code_data()))
        assert exc.value.errors["code"] == "این کد قبلاً ساخته شده است."
    finally:
        db.close()


def test_editing_the_same_code_row_is_not_a_duplicate():
    db = _session()
    db.add(DiscountCode(id="existing", code="YALDA25", title_fa="یلدا",
                        kind="percent", value=10,
                        valid_from=datetime(2026, 12, 4), valid_to=datetime(2026, 12, 5)))
    db.commit()
    req = _request()
    req.state.session = db
    try:
        asyncio.run(_view_for(DiscountCode).validate(
            req, _valid_code_data(id="existing")))
    finally:
        db.close()


def test_validate_turns_a_cleared_scope_field_into_an_empty_list():
    """`JSONField.parse_form_data` returns None for a cleared field; the column
    is NOT NULL, so the view must write `[]` instead of letting NULL through."""
    data = _valid_code_data(scope_plan_ids=None, scope_credit_pack_ids=None)
    asyncio.run(_view_for(DiscountCode).validate(_request(), data))
    assert data["scope_plan_ids"] == []
    assert data["scope_credit_pack_ids"] == []
