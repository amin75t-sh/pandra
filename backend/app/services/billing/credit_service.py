#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo: the learner-facing name for credits bought without a subscription.

Every change to `credit_balances` and the ledger row that explains it are
written together inside one SAVEPOINT (`begin_nested`). That buys two things:
the balance always equals SUM(ledger.delta), and a failed bamboo write rolls
back only itself — never the caller's own uncommitted work (a job just
enqueued for a feature the free plan locks has nothing committed before the
charge). Which source a charge comes from is EntitlementService's decision,
not this module's.
"""
import logging
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.errors import conflict
from backend.app.models.billing import CreditLedgerEntry, Payment
from backend.app.repositories.credit_repository import CreditRepository

log = logging.getLogger("billing")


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
                if not self.repo.debit(user_id, cost):
                    return False
                self.repo.add_entry(user_id=user_id, delta=-cost, kind="spend",
                                    feature_key=feature_key, ref=ref)
        except IntegrityError:
            log.error("billing: bamboo ref %s charged twice for user %s", ref, user_id)
            raise conflict("CREDIT_REF_REUSED", "این درخواست قبلاً ثبت شده است.")
        self.db.commit()
        return True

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
        try:
            with self.db.begin_nested():
                self.repo.credit(user_id, amount)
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
                self.repo.credit(user_id, delta)
            elif not self.repo.debit(user_id, -delta):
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
        self.repo.credit(payment.user_id, credits)
        self.repo.add_entry(user_id=payment.user_id, delta=credits, kind="purchase",
                            payment_id=payment.id)
