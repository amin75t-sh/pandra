#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pure discount arithmetic and the Bazaar dynamic-price token.

No DB and no request: Bazaar only understands a signed price, so these rules
are the whole contract between our coupon model and the store.
"""
from datetime import datetime, timedelta, timezone
import os
import time
import jwt
import pytest

from backend.app.services.billing import discounts

_NOW = datetime(2026, 12, 4, 12, 0, 0)


def test_normalize_code_strips_and_uppercases():
    assert discounts.normalize_code("  yalda25 \n") == "YALDA25"


def test_percent_rounds_down():
    assert discounts.compute_price("percent", 25, 790_000) == (197_500, 592_500)
    assert discounts.compute_price("percent", 33, 100_000) == (33_000, 67_000)


def test_fixed_rejects_a_final_price_below_the_floor():
    with pytest.raises(discounts.DiscountRejected) as exc:
        discounts.compute_price("fixed", 200_000, 150_000)
    assert exc.value.code == "DISCOUNT_PRICE_TOO_LOW"


def test_fixed_in_range():
    assert discounts.compute_price("fixed", 200_000, 500_000) == (200_000, 300_000)


def test_scope_both_empty_means_all():
    assert discounts.in_scope([], [], plan_id="p1", credit_pack_id=None) is True
    assert discounts.in_scope([], [], plan_id=None, credit_pack_id="k1") is True


def test_scope_plans_only_excludes_packs():
    assert discounts.in_scope(["p1"], [], plan_id="p1", credit_pack_id=None) is True
    assert discounts.in_scope(["p1"], [], plan_id="p1", credit_pack_id="k1") is False
    assert discounts.in_scope(["p2"], [], plan_id="p1", credit_pack_id=None) is False


def test_scope_packs_only_excludes_plans():
    assert discounts.in_scope([], ["k1"], plan_id=None, credit_pack_id="k1") is True
    assert discounts.in_scope([], ["k1"], plan_id="p1", credit_pack_id=None) is False


def test_window_state():
    assert discounts.window_state(_NOW, _NOW + timedelta(hours=1), _NOW) == "open"
    assert discounts.window_state(_NOW + timedelta(hours=1), _NOW + timedelta(hours=2), _NOW) == "not_started"
    assert discounts.window_state(_NOW - timedelta(hours=2), _NOW - timedelta(hours=1), _NOW) == "expired"


def test_token_claims_and_signature():
    token = discounts.build_dynamic_price_token(
        price_rials=592_500, sku="pandra_plan_6m", package_name="ir.pandra.bot",
        key="test-key", nonce="pay-1", ttl_seconds=900, now=_NOW)
    # `exp` is asserted as a value below; verifying it against the wall clock
    # would make this suite self-expire the afternoon of 2026-12-04.
    claims = jwt.decode(token, "test-key", algorithms=["HS256"],
                        options={"verify_exp": False})
    assert claims["price"] == 592_500
    assert claims["sku"] == "pandra_plan_6m"
    assert claims["package_name"] == "ir.pandra.bot"
    assert claims["nonce"] == "pay-1"
    assert claims["exp"] == int(
        (_NOW + timedelta(seconds=900)).replace(tzinfo=timezone.utc).timestamp())


def test_token_exp_is_unix_utc_under_a_non_utc_process_timezone():
    """`exp` must not shift with the host clock: naive timestamps are UTC."""
    original_tz = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Tehran"
    if hasattr(time, "tzset"):
        time.tzset()
    try:
        token = discounts.build_dynamic_price_token(
            price_rials=592_500, sku="pandra_plan_6m", package_name="ir.pandra.bot",
            key="test-key", nonce="pay-1", ttl_seconds=900, now=_NOW)
        claims = jwt.decode(token, "test-key", algorithms=["HS256"],
                            options={"verify_exp": False})
        expected = int(
            (_NOW + timedelta(seconds=900)).replace(tzinfo=timezone.utc).timestamp())
        assert claims["exp"] == expected
    finally:
        if original_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = original_tz
        if hasattr(time, "tzset"):
            time.tzset()
