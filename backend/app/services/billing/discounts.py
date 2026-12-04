#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pure discount arithmetic and the Bazaar dynamic-price JWT.

Bazaar has no coupon concept: this module turns our code into the one thing
the store understands, a signed one-time price. No DB, no HTTP — so the rules
are unit-testable without a session.
"""
import calendar
import re
from datetime import datetime, timedelta

import jwt

CODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
MIN_DISCOUNTED_PRICE_RIALS = 1_000


class DiscountRejected(Exception):
    def __init__(self, code: str, message_fa: str):
        super().__init__(message_fa)
        self.code = code
        self.message_fa = message_fa


def normalize_code(raw: str) -> str:
    return raw.strip().upper()


def compute_price(kind: str, value: int, price_rials: int) -> tuple[int, int]:
    """Return (discount_rials, final_rials) for one purchase.

    Percentages round down so the discount never exceeds what the code says.
    A fixed amount above the price is clamped, then the floor is enforced: a
    final price of 0 would make the order free, which Bazaar cannot express.
    """
    if kind == "percent":
        discount = price_rials * value // 100
    elif kind == "fixed":
        discount = min(value, price_rials)
    else:
        raise ValueError(f"unknown discount kind: {kind}")
    final = price_rials - discount
    if final < MIN_DISCOUNTED_PRICE_RIALS:
        raise DiscountRejected("DISCOUNT_PRICE_TOO_LOW", "تخفیف برای این پکیج قابل اعمال نیست.")
    return discount, final


def in_scope(
    scope_plan_ids: list[str],
    scope_credit_pack_ids: list[str],
    *,
    plan_id: str | None,
    credit_pack_id: str | None,
) -> bool:
    """Whether the thing being bought is covered by the code's scope.

    Both lists empty means every product. A plans-only code covers plans but
    not credit packs, and a packs-only code the reverse; the scope is never
    widened by the other list.
    """
    plans = list(scope_plan_ids or [])
    packs = list(scope_credit_pack_ids or [])
    if not plans and not packs:
        return True
    # The purchase being priced is the pack when it carries a pack id: a
    # plans-only code must not leak onto a credit pack even if the same
    # checkout also names a plan.
    if credit_pack_id is not None:
        return credit_pack_id in packs
    if plan_id is not None:
        return plan_id in plans
    return False


def window_state(valid_from: datetime, valid_to: datetime, now: datetime) -> str:
    if now < valid_from:
        return "not_started"
    if now > valid_to:
        return "expired"
    return "open"


def build_dynamic_price_token(
    *,
    price_rials: int,
    sku: str,
    package_name: str,
    key: str,
    nonce: str,
    ttl_seconds: int,
    now: datetime,
) -> str:
    """Sign the discounted price Bazaar should charge, bound to one purchase.

    `nonce` ties the token to our own order/payment id so a token cannot be
    replayed for a different checkout; `exp` keeps the window short.

    `exp` must be Unix UTC. Models store naive UTC, and `.timestamp()` would
    read a naive datetime in the process timezone (Asia/Tehran here), handing
    Bazaar an expiry 3.5 hours early. `calendar.timegm` treats naive input as
    UTC and also accepts an aware datetime.
    """
    exp = int(calendar.timegm((now + timedelta(seconds=ttl_seconds)).utctimetuple()))
    claims = {
        "price": int(price_rials),
        "package_name": package_name,
        "sku": sku,
        "exp": exp,
        "nonce": nonce,
    }
    return jwt.encode(claims, key, algorithm="HS256")
