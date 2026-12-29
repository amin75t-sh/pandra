#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Who may use what, how much of it is left, and who pays for it.

Two read paths for caps, and only two. A learner with a live subscription reads
that subscription's `limits_snapshot`, so a plan edited in the panel cannot
shrink what they already paid for. A learner without one reads the *live* free
plan row, because they have no subscription to snapshot — which is also what
makes free-tier tuning in the panel take effect immediately.

Two modes, chosen per learner by data (`Governance.bamboo`):

*Quota (legacy).* A subscription without `period_credits_snapshot`, or — with
no subscription — a free plan without `period_credits`. Caps are free
allowances. Bamboo (`CreditService`) is the second way past a wall, and only
for a learner WITHOUT a subscription: their free quota is spent first, then
bamboo. A legacy subscriber never spends bamboo and is never offered it.

*Bamboo.* A subscription with `period_credits_snapshot`, or a free plan with
`period_credits`. The gate (key in `limits`) is absolute — bamboo never opens
a locked feature; `daily`/`monthly` caps are ceilings, not allowances; and
every open use is paid in bamboo, except the unpriced `FREE_WHEN_UNPRICED`
keys. Any other open feature without a price is refused (fail closed).
"""
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Iterator, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from backend.app.errors import APIError, plan_required, quota_exceeded
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.features import (
    FEATURE_KEYS, FEATURE_LABELS_FA, FREE_WHEN_UNPRICED)

log = logging.getLogger("billing")

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _fa(n: int) -> str:
    return str(n).translate(_FA_DIGITS)


@dataclass(frozen=True)
class Governance:
    """What governs one learner right now: whether a live subscription does,
    the caps that apply, and whether the governing plan is a bamboo plan."""
    subscribed: bool
    limits: dict
    bamboo: bool


@dataclass
class Charge:
    """One unit reserved by `EntitlementService.reserve`: the ref it was
    charged under and the Tehran day its counter was bumped on, which is what
    a refund needs to undo exactly this charge and no other."""
    feature_key: str
    ref: str
    day: date
    amount: int = 1
    released: bool = False


class EntitlementService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = BillingRepository(db)

    # ---- plan resolution -------------------------------------------------
    def _resolve(self, user_id: str) -> Governance:
        """The subscription's snapshot when one is live, else the live free
        plan. Bamboo mode iff that source carries bamboo per period."""
        sub = self.repo.active_subscription(user_id)
        if sub is not None:
            return Governance(True, sub.limits_snapshot or {},
                              sub.period_credits_snapshot is not None)
        free = self.repo.free_plan()
        if free is None:
            # Seeding runs in init_db, so this means a broken deployment rather
            # than a new user. Locking everything is the safe read.
            log.error("billing: no free plan row — everything is locked")
            return Governance(False, {}, False)
        return Governance(False, free.limits or {}, free.period_credits is not None)

    def _govern(self, user_id: str) -> Governance:
        """`_resolve`, after handing out any free bamboo now due.

        Before the v2 policy boundary the legacy top-up path still runs; from
        the boundary on, the versioned ledger policy owns free grants (welcome
        10 once for new accounts, full monthly 5 from the next Jalali month).
        Disabling the policy stops grants entirely — it never falls back to the
        old top-up-to-cap path.
        """
        free = self.repo.free_plan()
        if free is not None and (free.welcome_credits is not None
                                 or free.period_credits is not None):
            from backend.app.services.billing.free_credit_policy import (
                ensure_free_credit_state, policy_active, policy_start)
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if policy_active() and now >= policy_start():
                ensure_free_credit_state(
                    self.db, user_id, today=windows.tehran_today())
            elif policy_active() and now < policy_start():
                # Historical behaviour before the boundary instant (used by
                # legacy tests and pre-deployment environments).
                sub = self.repo.active_subscription(user_id)
                # A legacy (quota) subscriber still gets the free top-up, per spec.
                eligible = sub is None or sub.period_credits_snapshot is None
                CreditService(self.db).ensure_free_grants(
                    user_id, free, eligible_for_monthly=eligible,
                    today=windows.tehran_today())
        return self._resolve(user_id)

    def limits_for(self, user_id: str) -> dict:
        return self._resolve(user_id).limits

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

    def _quota_wall(self, user_id: str, feature_key: str,
                    caps: Optional[dict]) -> Optional[APIError]:
        """The 402 these caps raise right now, or None when there is room."""
        label = FEATURE_LABELS_FA[feature_key]
        if caps is None:
            return plan_required(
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
        if not exceeded:
            return None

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
        return quota_exceeded(
            f"سهمیهٔ «{label}» برای {period} تمام شد. "
            f"برای ادامه، پلن خود را ارتقا دهید.",
            {"feature": feature_key, "scope": scope, "limit": limit,
             "used": used, "resets_at": resets_at.isoformat()})

    @staticmethod
    def _offer_bamboo(wall: APIError, feature_key: str, price: Optional[int],
                      balance: int) -> APIError:
        """The same wall, telling a learner without a subscription what bamboo
        would cost here. The code is unchanged so existing clients keep working."""
        details = {**wall.details, "credit_price": price, "credit_balance": balance}
        message = wall.message
        if price is not None:
            # What a client that cannot sell bamboo (the store channels) shows.
            details["plan_message"] = wall.message
            label = FEATURE_LABELS_FA[feature_key]
            if wall.code == "PLAN_REQUIRED":
                message = (f"«{label}» در پلن رایگان نیست. "
                           f"با {_fa(price)} بامبو استفاده کن یا اشتراک بگیر.")
            else:
                period = "امروز" if details.get("scope") == "daily" else "این ماه"
                message = (f"سهمیهٔ «{label}» برای {period} تمام شد. "
                           f"با {_fa(price)} بامبو ادامه بده یا اشتراک بگیر.")
        return APIError(wall.status_code, wall.code, message, details)

    def check(self, user_id: str, feature_key: str) -> None:
        """Raise a 402 unless the quota has room or — without a subscription —
        the bamboo balance covers one use."""
        self._validate(feature_key)
        gov = self._govern(user_id)
        if gov.bamboo:
            return self._check_bamboo(user_id, feature_key, gov.limits)
        subscribed, limits = gov.subscribed, gov.limits
        wall = self._quota_wall(user_id, feature_key, limits.get(feature_key))
        if wall is None:
            return
        if subscribed:
            raise wall
        credits = CreditService(self.db)
        price = credits.price(feature_key)
        balance = credits.balance(user_id)
        if price is not None and balance >= price:
            return
        raise self._offer_bamboo(wall, feature_key, price, balance)

    # ---- bamboo mode -----------------------------------------------------
    @staticmethod
    def _unpriced_wall(feature_key: str) -> APIError:
        label = FEATURE_LABELS_FA[feature_key]
        return plan_required(f"«{label}» فعلاً در دسترس نیست.",
                             {"feature": feature_key, "unpriced": True})

    @staticmethod
    def _credits_wall(feature_key: str, price: int, balance: int) -> APIError:
        """Out of bamboo. Same code as a spent quota so shipped clients show a
        paywall; `scope="credits"` and no `resets_at` tell them it is not one."""
        label = FEATURE_LABELS_FA[feature_key]
        return quota_exceeded(
            f"بامبوی کافی برای «{label}» نداری؛ {_fa(price)} بامبو لازم است. "
            f"شارژ کن یا پلن بالاتر بگیر.",
            {"feature": feature_key, "scope": "credits", "credit_price": price,
             "credit_balance": balance})

    def _check_bamboo(self, user_id: str, feature_key: str, limits: dict) -> None:
        """Gate, then ceiling, then price, then balance — first wall raises."""
        wall = self._quota_wall(user_id, feature_key, limits.get(feature_key))
        if wall is not None:
            raise wall
        credits = CreditService(self.db)
        price = credits.price(feature_key)
        if price is None:
            if feature_key in FREE_WHEN_UNPRICED:
                return
            log.error("billing: open feature %s has no bamboo price — refused", feature_key)
            raise self._unpriced_wall(feature_key)
        balance = credits.balance(user_id)
        if balance >= price:
            return
        raise self._credits_wall(feature_key, price, balance)

    def _consume_bamboo(self, user_id: str, feature_key: str, limits: dict,
                        amount: int, ref: Optional[str],
                        day: Optional[date] = None) -> None:
        """`_check_bamboo`'s order, charging as it goes. The usage counter is
        bumped first even without caps (it is the ceiling's record), and is
        restored on every refusal after it."""
        caps = limits.get(feature_key)
        if caps is None:
            raise self._quota_wall(user_id, feature_key, None)
        day = day or windows.tehran_today()
        over = self._charge_quota(user_id, feature_key, caps, amount, day=day)
        if over is not None:
            raise (self._quota_wall(user_id, feature_key, caps)
                   or self._fallback_wall(feature_key, caps, over))
        credits = CreditService(self.db)
        price = credits.price(feature_key)
        if price is None:
            if feature_key in FREE_WHEN_UNPRICED:
                return
            self.repo.bump(user_id, feature_key, day, -amount)
            log.error("billing: open feature %s has no bamboo price — refused", feature_key)
            raise self._unpriced_wall(feature_key)
        try:
            paid = credits.spend(user_id, feature_key, ref or str(uuid4()), units=amount)
        except APIError:
            # CREDIT_REF_REUSED: refused, so the use must not stay counted.
            self.repo.bump(user_id, feature_key, day, -amount)
            raise
        if paid:
            return
        self.repo.bump(user_id, feature_key, day, -amount)
        raise self._credits_wall(feature_key, price, credits.balance(user_id))

    def _refund_bamboo(self, user_id: str, feature_key: str, amount: int,
                       day: Optional[date], ref: Optional[str]) -> None:
        """Bamboo mode counts every use, so a refund gives back both: the
        bamboo `ref` paid (if any) and the counter of `day`. A `ref` already
        refunded is answered without touching the counter again."""
        if ref is not None:
            credits = CreditService(self.db)
            if credits.repo.entry("refund", ref) is not None:
                return
            credits.refund(user_id, ref)
        self.repo.bump(user_id, feature_key, day or windows.tehran_today(), -amount)

    def _snapshot_bamboo(self, user_id: str, subscribed: bool, limits: dict) -> dict:
        """Every feature with its bamboo price (subscribers spend bamboo too);
        `daily`/`monthly` only where a ceiling exists."""
        credits = CreditService(self.db)
        day = windows.tehran_today()
        features = {}
        for key in sorted(FEATURE_KEYS):
            caps = limits.get(key)
            entry = {"locked": caps is None, "label_fa": FEATURE_LABELS_FA[key],
                     "credit_price": credits.price(key)}
            if caps and (caps.get("daily") is not None or caps.get("monthly") is not None):
                daily_used, monthly_used = self.repo.used(user_id, key, day)
                entry["daily"] = {"limit": caps.get("daily"), "used": daily_used}
                entry["monthly"] = {"limit": caps.get("monthly"), "used": monthly_used}
            features[key] = entry
        plan = self.plan_label(user_id)
        if subscribed:
            sub = self.repo.active_subscription(user_id)
            plan["period_credits"] = sub.period_credits_snapshot if sub else None
        else:
            free = self.repo.free_plan()
            plan["period_credits"] = free.period_credits if free else None
            plan["next_top_up_at"] = windows.next_monthly_reset().isoformat()
        return {"plan": plan, "features": features, "credits": credits.breakdown(user_id)}

    # ---- quota counter ---------------------------------------------------
    def _charge_quota(self, user_id: str, feature_key: str, caps: dict,
                      amount: int, day: Optional[date] = None) -> Optional[str]:
        """Charge first, then compare the result to the cap. None when it fit;
        otherwise the scope that overran, with the counter already restored.

        `check()` followed by `repo.bump()` would be read-then-write: N
        concurrent requests against a cap of 1 could all read 0 and all
        proceed. `bump()`'s UPSERT is the atomic step, so it goes first.

        `bump()` commits internally, so the restore below is a COMPENSATING
        decrement, not a rollback; its floor-at-zero keeps that safe against a
        concurrent refund. The DAILY scope is exact. The MONTHLY scope is a SUM
        re-read after the daily write, so two racers can each see the other's
        write and both back out — over-denying, never over-granting. For a
        learner without a subscription and with a bamboo price, both then pay
        bamboo even though one free unit remained: rare, never over-grants, may
        overcharge one unit.

        `day` (default: today in Tehran) lets a caller that must restore the
        counter later decrement exactly the day that was charged.
        """
        day = day or windows.tehran_today()
        new_daily = self.repo.bump(user_id, feature_key, day, amount)
        daily_limit = caps.get("daily")
        if daily_limit is not None and new_daily > daily_limit:
            self.repo.bump(user_id, feature_key, day, -amount)
            return "daily"
        monthly_limit = caps.get("monthly")
        if monthly_limit is not None:
            _, monthly_used = self.repo.used(user_id, feature_key, day)
            if monthly_used > monthly_limit:
                self.repo.bump(user_id, feature_key, day, -amount)
                return "monthly"
        return None

    def consume(self, user_id: str, feature_key: str, amount: int = 1,
                ref: Optional[str] = None, day: Optional[date] = None) -> None:
        """Charge one use: the quota when it has room, else — only without
        a subscription — bamboo. Generating routes call it through `reserve`,
        before the work.

        `ref` names this unit of work so a later `refund(ref=...)` can find
        which source paid. Callers that never refund may omit it. `day` is the
        Tehran day to count it on (default today); a caller that will refund
        later passes the day it captured, so both land on the same counter.

        Charging AFTER the work (`check`, work, `consume`) lets N concurrent
        requests all pass `check` and all get the work, with only one of them
        paying. Routes that generate use `reserve` instead.

        On a refusal the error is not raised inline: `check()` re-reads both
        scopes fresh and reports the latest reset (see `_quota_wall`), plus
        the bamboo offer. `POST /api/roadmaps/generate/stream` and the tutor
        stream route charge with no `gate()` pre-check, so this report is the
        only one their learners see.
        """
        self._validate(feature_key)
        gov = self._govern(user_id)
        if gov.bamboo:
            return self._consume_bamboo(user_id, feature_key, gov.limits, amount, ref, day)
        subscribed, limits = gov.subscribed, gov.limits
        caps = limits.get(feature_key)
        over = None
        if caps is not None:
            over = self._charge_quota(user_id, feature_key, caps, amount, day=day)
            if over is None:
                return
        if not subscribed and CreditService(self.db).spend(
                user_id, feature_key, ref or str(uuid4()), units=amount):
            return
        self.check(user_id, feature_key)
        raise self._fallback_wall(feature_key, caps, over)

    @staticmethod
    def _fallback_wall(feature_key: str, caps: Optional[dict],
                       over: Optional[str]) -> APIError:
        """Defensive only: `check()` above must raise after a refused charge,
        because the restored state is exactly the one that refused it. It may
        not for `amount > 1` straddling a cap, or when a concurrent purchase
        lands in between — an unpaid use must not silently succeed then."""
        label = FEATURE_LABELS_FA[feature_key]
        if caps is None or over is None:
            return plan_required(
                f"«{label}» در پلن فعلی شما نیست. برای استفاده، پلن خود را ارتقا دهید.",
                {"feature": feature_key})
        limit = caps.get(over)
        resets_at = (windows.next_daily_reset() if over == "daily"
                     else windows.next_monthly_reset())
        period = "امروز" if over == "daily" else "این ماه"
        return quota_exceeded(
            f"سهمیهٔ «{label}» برای {period} تمام شد. برای ادامه، پلن خود را ارتقا دهید.",
            {"feature": feature_key, "scope": over, "limit": limit,
             "used": limit, "resets_at": resets_at.isoformat()})

    def refund(self, user_id: str, feature_key: str, amount: int = 1,
               day: Optional[date] = None, ref: Optional[str] = None) -> None:
        """Give back a unit to whichever source paid for it.

        With `ref`, the ledger answers: a bamboo charge goes back as bamboo
        (once, however often this is called). Otherwise — or when bamboo never
        paid for `ref` — the quota counter of `day` is decremented. `day` is
        the Tehran date the charge landed on, not today: a job enqueued before
        local midnight and failing after it would otherwise credit the wrong
        counter.

        In bamboo mode every use is counted, so both go back (`_refund_bamboo`).
        """
        self._validate(feature_key)
        if self._resolve(user_id).bamboo:
            return self._refund_bamboo(user_id, feature_key, amount, day, ref)
        if ref is not None and CreditService(self.db).refund(user_id, ref):
            return
        self.repo.bump(user_id, feature_key, day or windows.tehran_today(), -amount)

    # ---- reserve before the work ----------------------------------------
    def acquire_charge(self, user_id: str, feature_key: str, *, ref: str,
                       amount: int = 1, day: Optional[date] = None) -> Charge:
        """Charge one unit up front and return the receipt needed to refund it."""
        charge = Charge(
            feature_key=feature_key,
            ref=ref,
            day=day or windows.tehran_today(),
            amount=amount,
        )
        self.consume(user_id, feature_key, amount=amount, ref=charge.ref, day=charge.day)
        return charge

    @contextmanager
    def reserve(self, user_id: str, feature_key: str, amount: int = 1,
                ref: Optional[str] = None,
                day: Optional[date] = None) -> Iterator[Charge]:
        """Charge one use BEFORE the work, and give it back if the work raises.

        The paid unit is what makes a concurrent request wait its turn: the
        charge itself is the atomic step (an UPSERT, or a conditional bamboo
        UPDATE), so of N concurrent requests for the last unit exactly one
        gets past this line and the rest are refused before any work starts.
        Checking first and charging after the work let all N through.

        Always charged under a ref (one is made when the caller has none), so
        a bamboo-paid unit goes back to bamboo and never onto the counter. The
        original exception is re-raised unchanged. A body that finishes but
        did no billable work (a cache hit, an idempotent retry) calls
        `release` itself.
        """
        charge = self.acquire_charge(
            user_id,
            feature_key,
            ref=ref or f"{feature_key}:{uuid4()}",
            amount=amount,
            day=day,
        )
        try:
            yield charge
        except Exception:
            # The failed work may have left the session mid-transaction; the
            # charge is already committed, so this cannot undo it.
            try:
                self.db.rollback()
            except Exception:  # noqa: BLE001
                log.exception("billing: rollback before refund failed")
            self.release(user_id, charge)
            raise

    def release(self, user_id: str, charge: Charge) -> None:
        """Give back a reserved unit, at most once per `Charge`. Never raises:
        a failed refund must not replace the error the learner is about to
        see, so it is only logged."""
        if charge.released:
            return
        charge.released = True
        try:
            self.refund(user_id, charge.feature_key, amount=charge.amount,
                        day=charge.day, ref=charge.ref)
        except Exception:  # noqa: BLE001
            log.exception("billing: refund of %s for user %s did not apply",
                          charge.ref, user_id)

    # ---- reporting -------------------------------------------------------
    def _free_credit_snapshot(self, user_id: str) -> dict:
        """Real ledger facts for the B2 UI (read-only). The welcome message is
        shown only when a policy grant actually exists, and the monthly notice
        only when this Jalali month's grant was really recorded."""
        from sqlalchemy import select
        from backend.app.models.billing import CreditLedgerEntry, CreditLot
        from backend.app.models.analytics import AnalyticsEvent
        from backend.app.config import settings

        version = settings.FREE_CREDIT_POLICY_VERSION
        note = f"policy:{version}"
        welcome_entry = self.db.execute(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.user_id == user_id,
                CreditLedgerEntry.kind == "welcome",
                CreditLedgerEntry.ref == f"welcome:{user_id}")
        ).scalars().first()
        welcome_lot = self.db.execute(
            select(CreditLot).where(CreditLot.ref == f"welcome:{user_id}")
        ).scalar_one_or_none()
        policy_welcome = bool(
            welcome_entry is not None and welcome_lot is not None
            and (welcome_entry.note or "").startswith("policy:"))
        today = windows.tehran_today()
        jy, jm = windows.jalali_year_month(today)
        month_ref = f"free:{user_id}:{jy:04d}{jm:02d}"
        month_lot = self.db.execute(
            select(CreditLot).where(CreditLot.ref == month_ref)
        ).scalar_one_or_none()
        month_entry = self.db.execute(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.user_id == user_id,
                CreditLedgerEntry.kind == "free_monthly",
                CreditLedgerEntry.ref == month_ref)
        ).scalars().first()
        month_granted = bool(
            month_lot is not None and month_lot.amount > 0
            and month_entry is not None)
        from backend.app.services.analytics.events import pseudonym
        welcome_seen = self.db.execute(
            select(AnalyticsEvent.id).where(
                AnalyticsEvent.user_key == pseudonym(user_id),
                AnalyticsEvent.event_type == "welcome_gift_seen")
        ).first() is not None
        return {
            "policy_version": version,
            "policy_enabled": bool(settings.FREE_CREDIT_POLICY_ENABLED),
            "monthly_credits": int(settings.FREE_CREDIT_MONTHLY),
            "welcome": {
                "granted": policy_welcome,
                "amount": int(welcome_lot.amount) if policy_welcome and welcome_lot else 0,
                "seen": welcome_seen,
            },
            "monthly": {
                "granted": month_granted,
                "amount": int(month_lot.amount) if month_granted and month_lot else 0,
                "ref": month_ref if month_granted else None,
                "month": f"{jy:04d}{jm:02d}",
            },
        }

    def snapshot(self, user_id: str) -> dict:
        """What `GET /billing/me` returns: enough for the UI to show a lock
        *before* the learner walks into a 402. A subscriber is shown no bamboo
        price, because bamboo is never spent while subscribed (bamboo mode:
        `_snapshot_bamboo`)."""
        gov = self._govern(user_id)
        if gov.bamboo:
            snap = self._snapshot_bamboo(user_id, gov.subscribed, gov.limits)
            snap["free_credit"] = self._free_credit_snapshot(user_id)
            return snap
        subscribed, limits = gov.subscribed, gov.limits
        credits = CreditService(self.db)
        day = windows.tehran_today()
        features = {}
        for key in sorted(FEATURE_KEYS):
            price = None if subscribed else credits.price(key)
            caps = limits.get(key)
            if caps is None:
                features[key] = {"locked": True, "label_fa": FEATURE_LABELS_FA[key],
                                 "credit_price": price}
                continue
            daily_used, monthly_used = self.repo.used(user_id, key, day)
            features[key] = {
                "locked": False,
                "label_fa": FEATURE_LABELS_FA[key],
                "daily": {"limit": caps.get("daily"), "used": daily_used},
                "monthly": {"limit": caps.get("monthly"), "used": monthly_used},
                "credit_price": price,
            }
        return {"plan": self.plan_label(user_id), "features": features,
                "credits": credits.breakdown(user_id),
                "free_credit": self._free_credit_snapshot(user_id)}
