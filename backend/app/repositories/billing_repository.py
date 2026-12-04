#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data access for the paywall: subscriptions, plans and usage counters."""
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditPack, DiscountCode, DiscountRedemption, Plan, Payment, Subscription, UsageCounter)
from backend.app.services.billing import windows


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def dialect_insert(db: Session):
    """`ON CONFLICT` is dialect-specific and this app runs on SQLite in dev
    and PostgreSQL in prod, so the construct is chosen per bind rather than
    imported once. Shared by every UPSERT in billing (usage and bamboo)."""
    name = db.get_bind().dialect.name
    if name == "postgresql":
        return pg_insert
    if name == "sqlite":
        return sqlite_insert
    raise RuntimeError(f"billing: unsupported dialect {name!r} for UPSERT")


class BillingRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- subscriptions & plans ------------------------------------------
    def active_subscription(self, user_id: str,
                            now: Optional[datetime] = None,
                            fresh: bool = False) -> Optional[Subscription]:
        """`status` is only a label — nothing sweeps it — so the date is part of
        the predicate. Without it the first learner whose month ran out would
        keep full access forever.

        `fresh` overwrites an already-loaded row with what the database holds
        now: a caller that has just taken `lock_user` must not extend an
        `ends_at` this session read before another settle committed."""
        moment = now or _now()
        stmt = (select(Subscription)
                .where(Subscription.user_id == user_id,
                       Subscription.status == "active",
                       Subscription.ends_at > moment)
                .order_by(Subscription.ends_at.desc()))
        if fresh:
            stmt = stmt.execution_options(populate_existing=True)
        return self.db.execute(stmt).scalars().first()

    def lock_user(self, user_id: str) -> None:
        """`SELECT … FOR UPDATE` on the learner's row, held until the caller
        commits. Two payments of one learner lock two different Payment rows,
        so without this they both read the same current subscription: the
        same plan extended once for two purchases (each writes `ends_at = X +
        days`), or two active subscriptions. Taken after the Payment row's
        lock, always in that order, so two settles cannot deadlock.

        A no-op on SQLite, like the Payment locks (see
        `payment_by_ref_for_update`): only PostgreSQL proves it."""
        self.db.execute(select(User.id).where(User.id == user_id).with_for_update())

    def free_plan(self) -> Optional[Plan]:
        return self.db.execute(
            select(Plan).where(Plan.is_free.is_(True))
            .order_by(Plan.created_at)).scalars().first()

    def plan_by_id(self, plan_id: str) -> Optional[Plan]:
        return self.db.get(Plan, plan_id)

    def credit_pack_by_id(self, pack_id: str) -> Optional[CreditPack]:
        return self.db.get(CreditPack, pack_id)

    def purchasable_credit_packs(self) -> list[CreditPack]:
        return list(self.db.execute(
            select(CreditPack).where(CreditPack.is_archived.is_(False))
            .order_by(CreditPack.sort_order, CreditPack.price_rials)).scalars())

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
        return dialect_insert(self.db)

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

        An UPSERT rather than read-add-write, so the returned value reflects
        every concurrent bump already committed at the moment this one lands
        — no lost updates, no two racers both reading the same stale count.

        This method does NOT by itself enforce any cap — it has no cap to
        enforce; a `delta` is applied unconditionally and the new total is
        just handed back. Two concurrent calls against a cap of one both
        land here (the counter goes to 2); it is `EntitlementService.
        consume()`'s job to compare what this returns against the cap and
        issue a compensating decrement (another call here, with a negative
        `delta`) when it's over. A refund floors at zero, which stops the
        counter going negative but NOT a second refund of the same unit from
        handing out an extra one: callers refund once per charge (see
        `EntitlementService.release`).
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

    def payment_by_token_hash(self, gateway: str, token_hash: str) -> Optional[Payment]:
        return self.db.execute(
            select(Payment).where(Payment.gateway == gateway,
                                  Payment.purchase_token_hash == token_hash)
        ).scalars().first()

    def open_store_payment(self, user_id: str, gateway: str, channel: str,
                           since: datetime, *, plan_id: Optional[str] = None,
                           credit_pack_id: Optional[str] = None,
                           discount_code_id: Optional[str] = None) -> Optional[Payment]:
        """The learner's still-pending order for this plan or pack, if one was
        started recently: a second tap on "buy" reuses it instead of piling up
        orders. Exactly one of `plan_id` / `credit_pack_id` is given.

        `discount_code_id` is part of the reuse key: a plain pending order is
        never handed back for a discounted checkout (its header already says
        the full price), and two different codes never share an order."""
        item = (Payment.credit_pack_id == credit_pack_id if credit_pack_id
                else Payment.plan_id == plan_id)
        return self.db.execute(
            select(Payment).where(
                Payment.user_id == user_id, item,
                Payment.gateway == gateway, Payment.channel == channel,
                Payment.status == "pending", Payment.created_at >= since,
                Payment.discount_code_id == discount_code_id)
            .order_by(Payment.created_at.desc())).scalars().first()

    # ---- discount codes --------------------------------------------------
    def discount_code_by_code(self, code: str) -> Optional[DiscountCode]:
        return self.db.execute(
            select(DiscountCode).where(DiscountCode.code == code)).scalar_one_or_none()

    def discount_code_by_id(self, code_id: str) -> Optional[DiscountCode]:
        return self.db.get(DiscountCode, code_id)

    def discount_code_by_code_for_update(self, code: str) -> Optional[DiscountCode]:
        """Same row as `discount_code_by_code`, locked so two checkouts racing
        for the last use of a code serialise on the row instead of both
        counting the same pre-limit number. A no-op on SQLite, like the
        Payment locks (see `payment_by_ref_for_update`): only PostgreSQL
        proves it."""
        return self.db.execute(
            select(DiscountCode).where(DiscountCode.code == code)
            .with_for_update().execution_options(populate_existing=True)
        ).scalar_one_or_none()

    def discount_usage(self, code_id: str, user_id: str,
                       since: datetime) -> tuple[int, int, int, int]:
        """`(total_paid, user_paid, total_reserved, user_reserved)`.

        A reservation only holds a slot while its order can still be checked
        out: it is counted once its payment was created after `since` and is
        still pending. An abandoned order that fell out of the reuse window
        stops blocking the code (its redemption is left for the settle/release
        paths to close out)."""
        paid = select(func.count()).select_from(DiscountRedemption).where(
            DiscountRedemption.code_id == code_id, DiscountRedemption.status == "paid")
        paid_user = paid.where(DiscountRedemption.user_id == user_id)
        reserved = (select(func.count()).select_from(DiscountRedemption)
                    .join(Payment, Payment.id == DiscountRedemption.payment_id)
                    .where(
                        DiscountRedemption.code_id == code_id,
                        DiscountRedemption.status == "reserved",
                        Payment.status == "pending",
                        Payment.created_at > since))
        reserved_user = reserved.where(DiscountRedemption.user_id == user_id)
        return tuple(self.db.execute(q).scalar_one()
                     for q in (paid, paid_user, reserved, reserved_user))

    def add_redemption(self, *, code_id: str, user_id: str, payment_id: str,
                       amount_rials: int) -> DiscountRedemption:
        row = DiscountRedemption(code_id=code_id, user_id=user_id, payment_id=payment_id,
                                 amount_rials=amount_rials, status="reserved")
        self.db.add(row)
        self.db.flush()
        return row

    def redemption_by_payment(self, payment_id: str) -> Optional[DiscountRedemption]:
        return self.db.execute(
            select(DiscountRedemption).where(DiscountRedemption.payment_id == payment_id)
        ).scalar_one_or_none()

    def payment_by_ref_for_update(self, gateway: str, ref: str) -> Optional[Payment]:
        """Same row as `payment_by_ref`, but with `SELECT ... FOR UPDATE`, and
        overwriting the copy this session may already hold (the caller read
        it unlocked before calling the gateway).

        Two callbacks for the same ref -- the PSP's own retry racing a
        learner's page refresh -- can both have a verdict in hand. This lock
        makes the second caller block until the first transaction commits or
        rolls back, so it then re-reads a settled row instead of racing it.
        It is taken AFTER the gateway's HTTP round-trip, never across it.

        NOTE: `with_for_update()` is a documented no-op on SQLite (SQLite has
        no row-level locking -- the whole database is locked at the file
        level instead, and even that only applies once a write actually
        starts). This app's dev/test environment runs on SQLite, so no test
        in this codebase can exercise or prove this lock actually blocks a
        second transaction; the guarantee only holds where this ships to
        production, on PostgreSQL. Do not read passing tests as coverage of
        the locking behavior itself.
        """
        return self.db.execute(
            select(Payment).where(Payment.gateway == gateway,
                                  Payment.gateway_ref == ref)
            .with_for_update()
            .execution_options(populate_existing=True)).scalar_one_or_none()

    def payment_by_id(self, payment_id: str) -> Optional[Payment]:
        return self.db.get(Payment, payment_id)

    def payment_by_id_for_update(self, payment_id: str) -> Optional[Payment]:
        """A store purchase is found by the order id the app carries, not by a
        gateway ref: the ref only exists once the store has confirmed it.
        Locked for the same reason as `payment_by_ref_for_update` (and with
        the same SQLite caveat), and likewise taken only after the store's
        HTTP answer is in."""
        return self.db.execute(
            select(Payment).where(Payment.id == payment_id)
            .with_for_update()
            .execution_options(populate_existing=True)).scalar_one_or_none()
