#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data access for bamboo: lots, prices and the ledger. Nothing here
commits — CreditService owns every transaction boundary."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from backend.app.models.billing import (
    CreditLedgerEntry, CreditLot, CreditLotDebit, FeatureCreditPrice)

FREE_SOURCES = ("welcome", "free_monthly")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class CreditRepository:
    def __init__(self, db: Session):
        self.db = db

    def balance(self, user_id: str) -> int:
        """Spendable bamboo: the sum of live (unexpired, non-empty) lots."""
        now = _now()
        return int(self.db.execute(
            select(func.coalesce(func.sum(CreditLot.remaining), 0)).where(
                CreditLot.user_id == user_id, CreditLot.remaining > 0,
                or_(CreditLot.expires_at.is_(None), CreditLot.expires_at > now))
        ).scalar_one())

    def live_lots(self, user_id: str, now: datetime) -> list[CreditLot]:
        """Lots that can be spent from, in spend order: expiring lots first
        (soonest first), then welcome/free_monthly, then everything else;
        ties by created_at."""
        lots = self.db.execute(
            select(CreditLot).where(
                CreditLot.user_id == user_id, CreditLot.remaining > 0,
                or_(CreditLot.expires_at.is_(None), CreditLot.expires_at > now))
        ).scalars().all()

        def key(lot: CreditLot):
            if lot.expires_at is not None:
                return (0, lot.expires_at, lot.created_at)
            tier = 1 if lot.source in FREE_SOURCES else 2
            return (tier, datetime.min, lot.created_at)

        return sorted(lots, key=key)

    def take(self, lot_id: str, amount: int) -> bool:
        """Take `amount` from one lot only if it is there: one conditional
        UPDATE, so two racers for the last unit cannot both succeed."""
        result = self.db.execute(
            update(CreditLot)
            .where(CreditLot.id == lot_id, CreditLot.remaining >= amount)
            .values(remaining=CreditLot.remaining - amount)
            .execution_options(synchronize_session="evaluate"))
        return result.rowcount == 1

    def give(self, lot_id: str, amount: int) -> None:
        self.db.execute(
            update(CreditLot).where(CreditLot.id == lot_id)
            .values(remaining=CreditLot.remaining + amount)
            .execution_options(synchronize_session="evaluate"))

    def add_lot(self, **fields) -> CreditLot:
        fields.setdefault("remaining", fields.get("amount", 0))
        lot = CreditLot(**fields)
        self.db.add(lot)
        self.db.flush()
        return lot

    def lot_by_ref(self, ref: str) -> Optional[CreditLot]:
        return self.db.execute(
            select(CreditLot).where(CreditLot.ref == ref)).scalar_one_or_none()

    def plan_lots(self, subscription_id: str) -> list[CreditLot]:
        """Every `plan` lot one subscription has granted, expired included."""
        return list(self.db.execute(
            select(CreditLot).where(CreditLot.subscription_id == subscription_id,
                                    CreditLot.source == "plan")).scalars())

    def get_lot(self, lot_id: str) -> Optional[CreditLot]:
        return self.db.get(CreditLot, lot_id)

    def add_debit(self, entry_id: str, lot_id: str, amount: int) -> None:
        self.db.add(CreditLotDebit(ledger_entry_id=entry_id, lot_id=lot_id,
                                   amount=amount))
        self.db.flush()

    def debits_for(self, entry_id: str) -> list[CreditLotDebit]:
        return list(self.db.execute(
            select(CreditLotDebit).where(CreditLotDebit.ledger_entry_id == entry_id)
        ).scalars())

    def lot_remaining_sum(self, user_id: str, sources: tuple[str, ...],
                          now: datetime) -> int:
        """Live remaining bamboo in lots of the given sources."""
        return int(self.db.execute(
            select(func.coalesce(func.sum(CreditLot.remaining), 0)).where(
                CreditLot.user_id == user_id, CreditLot.source.in_(sources),
                CreditLot.remaining > 0,
                or_(CreditLot.expires_at.is_(None), CreditLot.expires_at > now))
        ).scalar_one())

    def all_lots_remaining(self, user_id: str) -> int:
        """SUM(remaining) over every lot, expired included: what the ledger
        must add up to."""
        return int(self.db.execute(
            select(func.coalesce(func.sum(CreditLot.remaining), 0))
            .where(CreditLot.user_id == user_id)).scalar_one())

    def price(self, feature_key: str) -> Optional[int]:
        from backend.app.services.billing.features import CREDIT_CHARGEABLE_KEYS
        if feature_key not in CREDIT_CHARGEABLE_KEYS:
            return None
        row = self.db.get(FeatureCreditPrice, feature_key)
        return row.credits if row is not None and row.credits > 0 else None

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
