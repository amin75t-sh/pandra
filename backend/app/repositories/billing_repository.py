#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data access for the paywall: subscriptions, plans and usage counters."""
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend.app.models.billing import Plan, Payment, Subscription, UsageCounter
from backend.app.services.billing import windows


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class BillingRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- subscriptions & plans ------------------------------------------
    def active_subscription(self, user_id: str,
                            now: Optional[datetime] = None) -> Optional[Subscription]:
        """`status` is only a label — nothing sweeps it — so the date is part of
        the predicate. Without it the first learner whose month ran out would
        keep full access forever."""
        moment = now or _now()
        return self.db.execute(
            select(Subscription)
            .where(Subscription.user_id == user_id,
                   Subscription.status == "active",
                   Subscription.ends_at > moment)
            .order_by(Subscription.ends_at.desc())
        ).scalars().first()

    def free_plan(self) -> Optional[Plan]:
        return self.db.execute(
            select(Plan).where(Plan.is_free.is_(True))
            .order_by(Plan.created_at)).scalars().first()

    def plan_by_id(self, plan_id: str) -> Optional[Plan]:
        return self.db.get(Plan, plan_id)

    def plan_by_key(self, key: str) -> Optional[Plan]:
        return self.db.execute(
            select(Plan).where(Plan.key == key)).scalar_one_or_none()

    def purchasable_plans(self) -> list[Plan]:
        return list(self.db.execute(
            select(Plan)
            .where(Plan.is_archived.is_(False), Plan.is_free.is_(False))
            .order_by(Plan.sort_order, Plan.price_rials)).scalars())

    # ---- usage ----------------------------------------------------------
    def used(self, user_id: str, feature_key: str, day: date) -> tuple[int, int]:
        """`(daily, monthly)` — the monthly figure is a SUM over the Jalali
        month containing `day`, which is why no second table exists."""
        daily = self.db.execute(
            select(UsageCounter.count).where(
                UsageCounter.user_id == user_id,
                UsageCounter.feature_key == feature_key,
                UsageCounter.day == day)).scalar_one_or_none() or 0
        start, end = windows.jalali_month_bounds(day)
        monthly = self.db.execute(
            select(func.coalesce(func.sum(UsageCounter.count), 0)).where(
                UsageCounter.user_id == user_id,
                UsageCounter.feature_key == feature_key,
                UsageCounter.day >= start,
                UsageCounter.day <= end)).scalar_one()
        return int(daily), int(monthly)

    def _insert(self):
        """`ON CONFLICT` is dialect-specific and this app runs on SQLite in dev
        and PostgreSQL in prod, so the construct is chosen per bind rather than
        imported once."""
        name = self.db.get_bind().dialect.name
        if name == "postgresql":
            return pg_insert
        if name == "sqlite":
            return sqlite_insert
        raise RuntimeError(f"billing: unsupported dialect {name!r} for usage UPSERT")

    def _floor0(self, expr):
        """`GREATEST(expr, 0)` on PostgreSQL, `MAX(expr, 0)` on SQLite.

        Postgres has no scalar two-argument `max()` — there it is an aggregate,
        so the SQLite spelling compiles without error and then raises on the
        first real bump. Dispatched per bind for the same reason `_insert` is.
        """
        name = self.db.get_bind().dialect.name
        if name == "postgresql":
            return func.greatest(expr, 0)
        if name == "sqlite":
            return func.max(expr, 0)
        raise RuntimeError(f"billing: unsupported dialect {name!r} for usage UPSERT")

    def bump(self, user_id: str, feature_key: str, day: date, delta: int) -> int:
        """Atomically add `delta` and return the new daily count.

        An UPSERT rather than read-add-write: two concurrent requests on a cap of
        one must not both read zero and both be allowed. A refund (negative
        delta) floors at zero so a double refund cannot mint quota.
        """
        stmt = self._insert()(UsageCounter).values(
            user_id=user_id, feature_key=feature_key, day=day,
            count=max(delta, 0))
        stmt = stmt.on_conflict_do_update(
            index_elements=[UsageCounter.user_id, UsageCounter.feature_key,
                            UsageCounter.day],
            set_={"count": self._floor0(UsageCounter.count + delta)})
        self.db.execute(stmt)
        self.db.commit()
        return self.db.execute(
            select(UsageCounter.count).where(
                UsageCounter.user_id == user_id,
                UsageCounter.feature_key == feature_key,
                UsageCounter.day == day)).scalar_one()

    # ---- payments -------------------------------------------------------
    def payment_by_ref(self, gateway: str, ref: str) -> Optional[Payment]:
        return self.db.execute(
            select(Payment).where(Payment.gateway == gateway,
                                  Payment.gateway_ref == ref)).scalar_one_or_none()
