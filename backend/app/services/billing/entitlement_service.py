#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Who may use what, and how much of it is left.

Two read paths, and only two. A learner with a live subscription reads that
subscription's `limits_snapshot`, so a plan edited in the panel cannot shrink
what they already paid for. A learner without one reads the *live* free plan
row, because they have no subscription to snapshot — which is also what makes
free-tier tuning in the panel take effect immediately.
"""
import logging
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from backend.app.errors import plan_required, quota_exceeded
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.billing.features import FEATURE_KEYS, FEATURE_LABELS_FA

log = logging.getLogger("billing")


class EntitlementService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = BillingRepository(db)

    # ---- plan resolution -------------------------------------------------
    def limits_for(self, user_id: str) -> dict:
        sub = self.repo.active_subscription(user_id)
        if sub is not None:
            return sub.limits_snapshot or {}
        free = self.repo.free_plan()
        if free is None:
            # Seeding runs in init_db, so this means a broken deployment rather
            # than a new user. Locking everything is the safe read.
            log.error("billing: no free plan row — everything is locked")
            return {}
        return free.limits or {}

    def plan_label(self, user_id: str) -> dict:
        sub = self.repo.active_subscription(user_id)
        if sub is not None:
            plan = self.repo.plan_by_id(sub.plan_id)
            return {"key": sub.plan_key_snapshot,
                    "title_fa": plan.title_fa if plan else sub.plan_key_snapshot,
                    "ends_at": sub.ends_at.isoformat()}
        free = self.repo.free_plan()
        if free is None:
            # Same broken-deployment condition as limits_for — log it here too
            # rather than let this path fail silently with a bare "—".
            log.error("billing: no free plan row — plan_label has nothing to report")
        return {"key": free.key if free else None,
                "title_fa": free.title_fa if free else "—",
                "ends_at": None}

    # ---- checks ----------------------------------------------------------
    @staticmethod
    def _validate(feature_key: str) -> None:
        if feature_key not in FEATURE_KEYS:
            raise ValueError(f"unknown feature key: {feature_key!r}")

    def check(self, user_id: str, feature_key: str) -> None:
        """Raise a 402 if the feature is locked or its quota is spent."""
        self._validate(feature_key)
        caps = self.limits_for(user_id).get(feature_key)
        label = FEATURE_LABELS_FA[feature_key]
        if caps is None:
            raise plan_required(
                f"«{label}» در پلن فعلی شما نیست. برای استفاده، پلن خود را ارتقا دهید.",
                {"feature": feature_key})

        day = windows.tehran_today()
        daily_used, monthly_used = self.repo.used(user_id, feature_key, day)
        exceeded = []
        for scope, used, reset in (
            ("daily", daily_used, windows.next_daily_reset),
            ("monthly", monthly_used, windows.next_monthly_reset),
        ):
            limit = caps.get(scope)
            if limit is None:
                continue
            if used >= limit:
                exceeded.append((scope, used, limit, reset()))

        if exceeded:
            # Declaration order (daily, then monthly) is not binding order.
            # When both windows are spent in the same call, the daily counter
            # resets first but the learner stays locked out by the monthly one
            # right after — reporting the first-exceeded scope would tell them
            # "back tomorrow" when the real wait is weeks away. Report whichever
            # reset is *latest*: that is the constraint actually governing when
            # access returns. Monthly's reset is never earlier than daily's, so
            # this always resolves to monthly when both are exceeded — except on
            # the last day of the Jalali month, where the two instants coincide
            # exactly; the `e[0] == "monthly"` tiebreaker makes that case
            # deterministic too, rather than leaving it to declaration order.
            scope, used, limit, resets_at = max(
                exceeded, key=lambda e: (e[3], e[0] == "monthly"))
            period = "امروز" if scope == "daily" else "این ماه"
            raise quota_exceeded(
                f"سهمیهٔ «{label}» برای {period} تمام شد. "
                f"برای ادامه، پلن خود را ارتقا دهید.",
                {"feature": feature_key, "scope": scope, "limit": limit,
                 "used": used, "resets_at": resets_at.isoformat()})

    def consume(self, user_id: str, feature_key: str, amount: int = 1) -> None:
        """Charge first, then compare the result to the cap.

        `check()` followed by `repo.bump()` (the old shape) is read-then-write:
        N concurrent requests against a cap of 1 can all read 0 in `check()`
        and all proceed, because nothing stops them reading the same stale
        count. `bump()`'s UPSERT is the atomic step; this method now uses it
        as one — bump first, then look at what it returned — instead of
        wasting that atomicity behind a plain read.

        Two things this is honest about rather than actually solving:

        - `bump()` commits internally (see its docstring), so the refund
          below is a COMPENSATING decrement, not the spec's rollback: an
          overrun is briefly recorded as consumed before being corrected
          back down. `bump()`'s floor-at-zero makes that decrement safe
          against a concurrent refund undershooting.
        - The DAILY scope is exact: the UPSERT `bump()` runs is atomic, so
          two racers against a daily cap of 1 cannot both see a post-bump
          count of 1. The MONTHLY scope is NOT exact: it is a SUM re-read
          after the daily write is already durable, so two racers can each
          land within the daily cap, each re-read a monthly sum that already
          includes the other's write, and each independently decide they are
          over and refund — over-denying (both refuse) rather than
          over-granting. That fails closed, which is the direction that
          matters here, but it is not the same guarantee the daily scope has.

        On an overrun, the error is NOT raised inline from whichever scope
        this method happened to test first. `check()` deliberately reports
        whichever of the two windows resets LATEST when both are spent (see
        its docstring) — telling a learner "back tomorrow" when the real
        wait is weeks away is a lie. Testing daily first and raising
        immediately would reintroduce exactly that lie for callers where
        `consume()` is the ONLY enforcement (no `gate()` pre-check ahead of
        it): `POST /api/roadmaps/generate/stream` and
        `POST /api/app/tutor/sessions/{id}/messages/stream` both charge from
        inside the handler with no prior check. So instead of raising here,
        refund first (the counters are back to their pre-call state) and
        call `check()`, which re-reads both scopes fresh and raises with its
        own latest-reset selection — one true report, computed in one place.
        """
        self._validate(feature_key)
        caps = self.limits_for(user_id).get(feature_key)
        label = FEATURE_LABELS_FA[feature_key]
        if caps is None:
            raise plan_required(
                f"«{label}» در پلن فعلی شما نیست. برای استفاده، پلن خود را ارتقا دهید.",
                {"feature": feature_key})

        day = windows.tehran_today()
        new_daily = self.repo.bump(user_id, feature_key, day, amount)

        daily_limit = caps.get("daily")
        daily_over = daily_limit is not None and new_daily > daily_limit

        monthly_limit = caps.get("monthly")
        monthly_over = False
        if not daily_over and monthly_limit is not None:
            _, monthly_used = self.repo.used(user_id, feature_key, day)
            monthly_over = monthly_used > monthly_limit

        if daily_over or monthly_over:
            self.repo.bump(user_id, feature_key, day, -amount)
            self.check(user_id, feature_key)
            # Defensive fallback only, not the normal path: `check()` above
            # must raise for amount == 1 (the only value any caller passes
            # today), since refunding this call's own charge restores
            # exactly the pre-call state that made daily_over/monthly_over
            # true in the first place. It is not guaranteed to raise for
            # amount > 1 straddling the cap boundary (e.g. daily_limit=5,
            # pre-call used=4, amount=2: bumping to 6 trips daily_over, but
            # refunding back to 4 is UNDER cap, so a fresh check() sees
            # nothing wrong) -- nothing currently calls consume() with
            # amount > 1, so this is unreached in practice, but an over-cap
            # charge must not silently succeed if that ever changes.
            scope = "daily" if daily_over else "monthly"
            limit = daily_limit if daily_over else monthly_limit
            resets_at = (windows.next_daily_reset() if daily_over
                        else windows.next_monthly_reset())
            period = "امروز" if daily_over else "این ماه"
            raise quota_exceeded(
                f"سهمیهٔ «{label}» برای {period} تمام شد. برای ادامه، پلن خود را ارتقا دهید.",
                {"feature": feature_key, "scope": scope, "limit": limit,
                 "used": limit, "resets_at": resets_at.isoformat()})

    def refund(self, user_id: str, feature_key: str, amount: int = 1,
              day: Optional[date] = None) -> None:
        """Give back a unit charged on `day`.

        `day` is the Tehran date the charge landed on, not today. A job
        enqueued before local midnight and failing after it would otherwise
        credit the wrong counter — under-refunding the day that was charged
        and, worse, silently topping up the new day's quota if the learner
        has already used it. Keep the `None` default so existing same-day
        callers stay correct.
        """
        self._validate(feature_key)
        self.repo.bump(user_id, feature_key, day or windows.tehran_today(), -amount)

    # ---- reporting -------------------------------------------------------
    def snapshot(self, user_id: str) -> dict:
        """What `GET /billing/me` returns: enough for the UI to show a lock
        *before* the learner walks into a 402."""
        limits = self.limits_for(user_id)
        day = windows.tehran_today()
        features = {}
        for key in sorted(FEATURE_KEYS):
            caps = limits.get(key)
            if caps is None:
                features[key] = {"locked": True, "label_fa": FEATURE_LABELS_FA[key]}
                continue
            daily_used, monthly_used = self.repo.used(user_id, key, day)
            features[key] = {
                "locked": False,
                "label_fa": FEATURE_LABELS_FA[key],
                "daily": {"limit": caps.get("daily"), "used": daily_used},
                "monthly": {"limit": caps.get("monthly"), "used": monthly_used},
            }
        return {"plan": self.plan_label(user_id), "features": features}
