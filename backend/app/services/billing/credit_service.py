#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo: the learner-facing name for credits bought without a subscription.

Bamboo lives in lots (`credit_lots`), each with its own expiry. Every change
to a lot and the ledger row that explains it are written together inside one
SAVEPOINT (`begin_nested`). That buys two things: SUM(ledger.delta) always
equals SUM(remaining) over all the user's lots, and a failed bamboo write
rolls back only itself — never the caller's own uncommitted work (a job just
enqueued for a feature the free plan locks has nothing committed before the
charge). Which source a charge comes from is EntitlementService's decision,
not this module's.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.errors import conflict
from backend.app.models.billing import CreditBalance, CreditLedgerEntry, CreditLot, Payment, Plan, Subscription
from backend.app.services.billing.windows import jalali_year_month
from backend.app.repositories.credit_repository import FREE_SOURCES, CreditRepository, _now

log = logging.getLogger("billing")

PURCHASED_SOURCES = ("purchase", "legacy", "grant", "refund", "referral")


class _Short(Exception):
    """Raised inside a SAVEPOINT to roll back a take that could not finish."""


class CreditService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = CreditRepository(db)

    def balance(self, user_id: str) -> int:
        return self.repo.balance(user_id)

    def price(self, feature_key: str) -> Optional[int]:
        return self.repo.price(feature_key)

    def ledger_sum(self, user_id: str) -> int:
        return self.repo.ledger_sum(user_id)

    def has_spend(self, user_id: str, ref: str) -> bool:
        entry = self.repo.entry("spend", ref)
        return entry is not None and entry.user_id == user_id

    def has_refund(self, user_id: str, ref: str) -> bool:
        entry = self.repo.entry("refund", ref)
        return entry is not None and entry.user_id == user_id

    def spend(self, user_id: str, feature_key: str, ref: str, units: int = 1) -> bool:
        """Charge `units` uses of `feature_key`. False — with nothing written —
        when the feature has no bamboo price or the balance cannot cover it.

        `ref` names the unit of work; a refund finds this charge by it. A ref
        charged twice is a caller bug, refused as 409 rather than billed twice.
        """
        if not isinstance(units, int) or isinstance(units, bool) or units < 1:
            raise ValueError("units must be a positive integer")
        price = self.repo.price(feature_key)
        if price is None:
            return False
        cost = price * units
        try:
            with self.db.begin_nested():
                taken = self._take(user_id, cost)
                entry = self.repo.add_entry(user_id=user_id, delta=-cost, kind="spend",
                                            feature_key=feature_key, ref=ref)
                for lot_id, amount in taken:
                    self.repo.add_debit(entry.id, lot_id, amount)
        except _Short:
            return False
        except IntegrityError:
            log.error("billing: bamboo ref %s charged twice for user %s", ref, user_id)
            raise conflict("CREDIT_REF_REUSED", "این درخواست قبلاً ثبت شده است.")
        self.db.commit()
        return True

    def _take(self, user_id: str, cost: int) -> list[tuple[str, int]]:
        """Draw `cost` from live lots in spend order. Raises _Short — the
        caller's SAVEPOINT rolls the partial takes back — when the lots cannot
        cover it. A lost race may over-deny, never over-grant."""
        taken: list[tuple[str, int]] = []
        need = cost
        for lot in self.repo.live_lots(user_id, _now()):
            if need == 0:
                break
            part = min(lot.remaining, need)
            if not self.repo.take(lot.id, part):
                raise _Short()
            taken.append((lot.id, part))
            need -= part
        if need > 0:
            raise _Short()
        return taken

    def cap_free_bamboo(self, user_id: str, cap: int,
                        note: Optional[str] = None) -> int:
        """Reduce live welcome/free_monthly lots to at most `cap` total.

        Purchased, plan, referral, grant and legacy lots are untouched. The
        removed amount is written as one negative ledger adjustment plus a
        per-lot debit, so SUM(ledger) still equals SUM(lots). Returns the
        bamboo removed (0 when already within the cap)."""
        if cap < 0:
            raise ValueError("cap must be >= 0")
        now = _now()
        free_lots = [l for l in self.repo.live_lots(user_id, now)
                     if l.source in FREE_SOURCES]
        excess = sum(l.remaining for l in free_lots) - cap
        if excess <= 0:
            return 0
        taken: list[tuple[str, int]] = []
        with self.db.begin_nested():
            for lot in free_lots:
                if excess <= 0:
                    break
                part = min(lot.remaining, excess)
                if part <= 0:
                    continue
                if not self.repo.take(lot.id, part):
                    raise _Short()
                taken.append((lot.id, part))
                excess -= part
            removed = sum(amount for _, amount in taken)
            entry = self.repo.add_entry(
                user_id=user_id, delta=-removed, kind="grant",
                note=(note or f"cap:free_bamboo:{cap}")[:200])
            for lot_id, amount in taken:
                self.repo.add_debit(entry.id, lot_id, amount)
        self.db.commit()
        return removed

    def refund(self, user_id: str, ref: str) -> bool:
        """Give back what `ref` spent. True when `ref` was a bamboo charge of
        this learner's — including when it was already refunded, which is
        answered, not paid again. False when bamboo never paid for it, so the
        caller refunds its quota counter instead."""
        spend = self.repo.entry("spend", ref)
        if spend is None or spend.user_id != user_id:
            return False
        if self.repo.entry("refund", ref) is not None:
            return True
        amount = -spend.delta
        debits = self.repo.debits_for(spend.id)
        now = _now()
        try:
            with self.db.begin_nested():
                if debits:
                    for d in debits:
                        self.repo.give(d.lot_id, d.amount)
                        lot = self.repo.get_lot(d.lot_id)
                        if lot is not None and lot.expires_at is not None \
                                and lot.expires_at <= now:
                            log.info("billing: refund of %s returned %s bamboo to "
                                     "expired lot %s; not spendable", ref, d.amount, lot.id)
                else:
                    # Spent before lots existed: nothing to put back into.
                    self.repo.add_lot(user_id=user_id, source="refund", amount=amount,
                                      ref=f"refund:{ref}")
                self.repo.add_entry(user_id=user_id, delta=amount, kind="refund",
                                    feature_key=spend.feature_key, ref=ref)
        except IntegrityError:
            # A concurrent refund of the same ref won the unique constraint.
            log.warning("billing: bamboo refund for %s was already recorded", ref)
            return True
        self.db.commit()
        return True

    def grant(self, user_id: str, delta: int, note: str) -> CreditLedgerEntry:
        """Staff's manual credit (positive) or correction (negative)."""
        if not isinstance(delta, int) or isinstance(delta, bool) or delta == 0:
            raise ValueError("مقدار باید عدد صحیح غیرصفر باشد.")
        with self.db.begin_nested():
            if delta > 0:
                self.repo.add_lot(user_id=user_id, source="grant", amount=delta)
            else:
                try:
                    self._take(user_id, -delta)
                except _Short:
                    raise ValueError("موجودی بامبوی این کاربر کافی نیست.")
            entry = self.repo.add_entry(user_id=user_id, delta=delta, kind="grant",
                                        note=(note or "")[:200])
        self.db.commit()
        return entry

    def grant_purchase(self, payment: Payment) -> None:
        """Credit a settled pack purchase. Does NOT commit: the caller commits
        it together with `payment.status = "paid"`, the same rule
        `BillingService.activate` follows, so the two can never disagree.
        A second call for the same payment raises IntegrityError
        (uq_credit_ledger_payment), and the caller rolls back the whole
        purchase."""
        credits = payment.credits or 0
        if credits <= 0:
            raise ValueError(f"payment {payment.id} carries no bamboo to credit")
        self.repo.add_lot(user_id=payment.user_id, source="purchase", amount=credits,
                          ref=f"purchase:{payment.id}")
        self.repo.add_entry(user_id=payment.user_id, delta=credits, kind="purchase",
                            payment_id=payment.id)

    def add_granted_lot(self, user_id: str, source: str, amount: int, ref: str,
                        expires_at: Optional[datetime] = None,
                        subscription_id: Optional[str] = None,
                        note: Optional[str] = None) -> bool:
        """Create one lot and its ledger row (`kind=source`, `ref=ref`) in one
        SAVEPOINT. False — nothing written — when `ref` was already granted,
        including losing the race to a concurrent grant. Does NOT commit.
        An amount of 0 still records the lot, so that month counts as done.
        `note` carries the policy version for versioned grants."""
        if self.repo.lot_by_ref(ref) is not None:
            return False
        try:
            with self.db.begin_nested():
                self.repo.add_lot(user_id=user_id, source=source, amount=amount,
                                  expires_at=expires_at, subscription_id=subscription_id,
                                  ref=ref)
                self.repo.add_entry(user_id=user_id, delta=amount, kind=source, ref=ref,
                                    note=(note or None))
        except IntegrityError:
            log.warning("billing: bamboo lot not granted (ref already taken) "
                        "user_id=%s source=%s ref=%s", user_id, source, ref)
            return False
        return True

    def ensure_free_grants(self, user_id: str, free_plan: Plan,
                           eligible_for_monthly: bool, today: date) -> None:
        """Welcome bamboo once, then a monthly top-up of the free pool back to
        `period_credits` (never stacking). Idempotent by ref; commits only if
        it wrote something."""
        wrote = False
        if free_plan.welcome_credits:
            wrote |= self.add_granted_lot(
                user_id, "welcome", free_plan.welcome_credits, f"welcome:{user_id}")
        if free_plan.period_credits and eligible_for_monthly:
            jy, jm = jalali_year_month(today)
            ref = f"free:{user_id}:{jy:04d}{jm:02d}"
            if self.repo.lot_by_ref(ref) is None:
                have = self.repo.lot_remaining_sum(user_id, FREE_SOURCES, _now())
                wrote |= self.add_granted_lot(
                    user_id, "free_monthly", max(0, free_plan.period_credits - have), ref)
        if wrote:
            self.db.commit()

    def ensure_plan_periods(self, sub: Subscription, duration_days: int) -> None:
        """One `plan` lot of the snapshotted `period_credits` per paid period
        of `sub`, counted per renewal and never from elapsed time: the first
        lot when `sub` has none, then exactly one more each time `ends_at`
        moves past the latest lot's expiry by over half a period. At most one
        lot per call, so a late first receipt, a store cadence that drifts
        from `duration_days`, or a lapsed subscription reported renewed can
        never grant more than the one period that was paid. Each lot expires
        at `sub.ends_at` as it stood then; a six-month plan's one lot carries
        all its bamboo. Idempotent by the ref `plan:{sub.id}:{k}`. No-op for
        a legacy (quota) subscription. Does NOT commit."""
        if sub.period_credits_snapshot is None:
            return
        ends = sub.ends_at
        if ends.tzinfo is not None:
            ends = ends.astimezone(timezone.utc).replace(tzinfo=None)
        lots = self.repo.plan_lots(sub.id)
        if lots:
            if ends - max(l.expires_at for l in lots) <= timedelta(days=duration_days) / 2:
                return
            k = max(int(l.ref.rsplit(":", 1)[1]) for l in lots) + 1
        else:
            k = 1
        self.add_granted_lot(sub.user_id, "plan", sub.period_credits_snapshot,
                             f"plan:{sub.id}:{k}", expires_at=ends, subscription_id=sub.id)

    def breakdown(self, user_id: str) -> dict:
        now = _now()
        lots = self.repo.live_lots(user_id, now)
        plan = [l for l in lots if l.source == "plan"]
        return {
            "balance": sum(l.remaining for l in lots),
            "plan": ({"amount": sum(l.remaining for l in plan),
                      "expires_at": min(l.expires_at for l in plan).isoformat()}
                     if plan else None),
            "free": sum(l.remaining for l in lots if l.source in FREE_SOURCES),
            "purchased": sum(l.remaining for l in lots if l.source in PURCHASED_SOURCES),
        }


def migrate_legacy_balances(db: Session) -> int:
    """One `legacy` lot per pre-lots `credit_balances` row. No ledger row: the
    existing ledger already sums to the balance. Idempotent by the lot's ref.
    Commits; returns how many users were migrated."""
    migrated = 0
    for row in db.execute(select(CreditBalance).where(CreditBalance.balance > 0)).scalars():
        ref = f"legacy:{row.user_id}"
        if db.execute(select(CreditLot.id).where(CreditLot.ref == ref)).first():
            continue
        db.add(CreditLot(user_id=row.user_id, source="legacy", amount=row.balance,
                         remaining=row.balance, ref=ref))
        migrated += 1
    db.commit()
    return migrated
