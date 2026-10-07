#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data access for bamboo: balances, prices and the ledger. Nothing here
commits — CreditService owns every transaction boundary."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.models.billing import CreditBalance, CreditLedgerEntry, FeatureCreditPrice
from backend.app.repositories.billing_repository import dialect_insert


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class CreditRepository:
    def __init__(self, db: Session):
        self.db = db

    def balance(self, user_id: str) -> int:
        value = self.db.execute(
            select(CreditBalance.balance).where(CreditBalance.user_id == user_id)
        ).scalar_one_or_none()
        return int(value or 0)

    def price(self, feature_key: str) -> Optional[int]:
        from backend.app.services.billing.features import CREDIT_CHARGEABLE_KEYS
        if feature_key not in CREDIT_CHARGEABLE_KEYS:
            return None
        row = self.db.get(FeatureCreditPrice, feature_key)
        return row.credits if row is not None and row.credits > 0 else None

    def debit(self, user_id: str, amount: int) -> bool:
        """Take `amount` only if it is there: one conditional UPDATE, so two
        racers for the last unit cannot both succeed. False writes nothing."""
        result = self.db.execute(
            update(CreditBalance)
            .where(CreditBalance.user_id == user_id, CreditBalance.balance >= amount)
            .values(balance=CreditBalance.balance - amount, updated_at=_now())
            .execution_options(synchronize_session=False))
        return result.rowcount == 1

    def credit(self, user_id: str, amount: int) -> None:
        now = _now()
        stmt = dialect_insert(self.db)(CreditBalance).values(
            user_id=user_id, balance=amount, updated_at=now)
        stmt = stmt.on_conflict_do_update(
            index_elements=[CreditBalance.user_id],
            set_={"balance": CreditBalance.balance + amount, "updated_at": now})
        self.db.execute(stmt)

    def add_entry(self, **fields) -> CreditLedgerEntry:
        entry = CreditLedgerEntry(**fields)
        self.db.add(entry)
        self.db.flush()
        return entry

    def entry(self, kind: str, ref: str) -> Optional[CreditLedgerEntry]:
        return self.db.execute(
            select(CreditLedgerEntry).where(CreditLedgerEntry.kind == kind,
                                            CreditLedgerEntry.ref == ref)
        ).scalar_one_or_none()

    def ledger_sum(self, user_id: str) -> int:
        return int(self.db.execute(
            select(func.coalesce(func.sum(CreditLedgerEntry.delta), 0))
            .where(CreditLedgerEntry.user_id == user_id)).scalar_one())
