#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for the paywall: plans, subscriptions, payments, usage.

The paywall's four tables, and bamboo's six, and deliberately no new column
on `users`. The project has no Alembic — `create_all()` builds a brand-new table in full, while
`_sync_missing_columns` can only add *nullable* columns to a live one. New
tables are therefore the safe shape, and `payments` is needed for idempotency
regardless.
"""
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import (String, Integer, Boolean, DateTime, Date, JSON,
                        ForeignKey, UniqueConstraint, Index)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Plan(Base):
    """A purchasable (or free) plan. Rows are authored by staff in the admin
    panel, so this table is product configuration, not code.

    `limits` maps a feature key to its caps. Three rules, no exceptions:
      * key absent          -> hard lock (PLAN_REQUIRED)
      * {"daily": n, ...}   -> cap for that window
      * value null          -> unlimited
    The legal key set is the closed registry in services/billing/features.py;
    PlanView validates against it so a typo cannot silently become a hard lock.
    """
    __tablename__ = "plans"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    title_fa: Mapped[str] = mapped_column(String(80))
    is_free: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # For bazaar/myket the store console owns the price; this stays display-only
    # there and the authoritative amount is whatever the store reports back.
    price_rials: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Bamboo allotment, all nullable so a live table can gain them through
    # `_sync_missing_columns`. NULL = the plan carries no bamboo.
    period_credits: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    welcome_credits: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_featured: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    limits: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    gateway_skus: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class Subscription(Base):
    """One learner's entitlement window.

    The three `*_snapshot` columns are the point of this table: entitlement
    reads them, never the live Plan row, so editing a plan in the panel holds
    no power over a subscription's remaining term by itself — and archiving a
    plan cannot orphan its subscribers. That protection lasts until the
    subscription's NEXT RENEWAL, not for the term's whole remaining life: a
    renewal is priced at that day's `price_rials` (see `BillingService.
    checkout`) and re-snapshots all three fields to match (see `BillingService
    .activate`'s same-plan extend branch), on the ruling that a renewal is a
    new purchase of today's terms at today's price. So a learner who renews
    on day 5 of a 30-day term has their remaining 25 paid days moved to
    whatever the plan's caps are that day — including downward, if staff
    lowered them since the last purchase.

    `status` is a label, not the source of truth. Nothing sweeps it, so the
    predicate is always `status == "active" AND ends_at > now`.
    """
    __tablename__ = "subscriptions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(12), default="active", nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    ends_at: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(16), default="payment", nullable=False)
    plan_key_snapshot: Mapped[str] = mapped_column(String(40))
    price_rials_snapshot: Mapped[int] = mapped_column(Integer, default=0)
    limits_snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # NULL marks a legacy subscription (bought before bamboo plans).
    period_credits_snapshot: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (Index("subscriptions_user_status_idx", "user_id", "status"),)


class Payment(Base):
    """One purchase attempt. A financial record: read-only in the panel.

    `gateway_ref` is nullable until the gateway hands one back (redirect
    gateways issue it in `start`; store gateways bring it with the receipt).
    The uniqueness is per gateway, because two providers can hand out the same
    opaque string with no relation to each other.
    """
    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Nullable since bamboo: a Payment buys exactly one of a plan or a credit
    # pack (`credit_pack_id`), never both, never neither — BillingService is
    # what holds that. A database that predates this is relaxed once by
    # `database._relax_payment_plan_id`; `_sync_missing_columns` cannot.
    plan_id: Mapped[Optional[str]] = mapped_column(String(36), index=True, nullable=True)
    amount_rials: Mapped[int] = mapped_column(Integer, nullable=False)
    gateway: Mapped[str] = mapped_column(String(16), nullable=False)
    gateway_ref: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    channel: Mapped[str] = mapped_column(String(16), default="web", nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="pending", nullable=False)
    subscription_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    raw: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Store (Bazaar) purchases only, all nullable so a live table can gain them
    # through `_sync_missing_columns`. The purchase token itself is never kept:
    # `purchase_token_hash` (SHA-256) is enough to recognise a repeat. The
    # unique index exists on freshly created databases; on one that predates it
    # the service's own lookup and `uq_payment_gateway_ref` are the guard.
    product_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    purchase_token_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, unique=True)
    initiation_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    auto_renewing: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)

    # Bamboo purchases only. `credits` is the pack's size at checkout: editing
    # the pack in the panel later must not change what this order delivers,
    # and `raw` cannot carry it because `handle_callback` overwrites `raw`
    # with the gateway's verdict before settling.
    credit_pack_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    credits: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Discount coupon applied to this purchase, and the discount it carried.
    # Both nullable so a live table can gain them through `_sync_missing_columns`.
    discount_code_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    discount_amount_rials: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("gateway", "gateway_ref", name="uq_payment_gateway_ref"),
    )


class UsageCounter(Base):
    """One (learner, feature, Tehran day) tally.

    Day is the only stored window. The monthly cap is a SUM over the Jalali
    month's rows, which means no second table and no reset job: the window
    rolls over because the date does.
    """
    __tablename__ = "usage_counters"
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    feature_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CreditPack(Base):
    """A bundle of bamboo (the learner-facing name for credits) staff sell.

    Like `Plan`, this is product configuration authored in the panel. For a
    store, `gateway_skus` names the store's product and the store console owns
    the price; `price_rials` is then display-only. Never deleted, only
    archived — a Payment keeps pointing at the pack it bought.
    """
    __tablename__ = "credit_packs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    title_fa: Mapped[str] = mapped_column(String(80))
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    price_rials: Mapped[int] = mapped_column(Integer, nullable=False)
    gateway_skus: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class DiscountCode(Base):
    """A campaign or personal code, valid only on Cafe Bazaar."""
    __tablename__ = "discount_codes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    title_fa: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(8))          # "percent" | "fixed"
    value: Mapped[int] = mapped_column(Integer)
    valid_from: Mapped[datetime] = mapped_column(DateTime)
    valid_to: Mapped[datetime] = mapped_column(DateTime)
    scope_plan_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    scope_credit_pack_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # NULL = every learner may redeem it; a value limits it to that one learner
    # (a personal/influencer code). Plain String like the other cross-table ids:
    # `_sync_missing_columns` can add a nullable column but not a foreign key.
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    max_uses: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_uses_per_user: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    paid_uses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class DiscountRedemption(Base):
    """One checkout's claim on a code: reserved -> paid | released."""
    __tablename__ = "discount_redemptions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    payment_id: Mapped[str] = mapped_column(String(36), unique=True)
    amount_rials: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="reserved", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    settled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    __table_args__ = (
        Index("discount_redemptions_code_status_idx", "code_id", "status", "created_at"),
        Index("discount_redemptions_user_code_idx", "user_id", "code_id", "status"),
    )


class CreditBalance(Base):
    """One learner's bamboo, as a cache of SUM(credit_ledger.delta).

    It exists so a debit can be one conditional UPDATE (`WHERE balance >=
    cost`), which is atomic on SQLite and PostgreSQL alike. Every change to it
    is written in the same transaction as the ledger row that explains it
    (see CreditService), so the two never disagree.
    """
    __tablename__ = "credit_balances"
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class CreditLedgerEntry(Base):
    """Append-only bamboo history: purchase, spend, refund, grant.

    The two unique constraints are the idempotency guards. `(kind, ref)`: one
    unit of work is charged once and refunded once (a spend and its refund
    share the ref). `payment_id`: one payment credits once. Both are NULL on
    the kinds that do not use them, and NULLs never collide.
    """
    __tablename__ = "credit_ledger"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    feature_key: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    ref: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("kind", "ref", name="uq_credit_ledger_kind_ref"),
        UniqueConstraint("payment_id", name="uq_credit_ledger_payment"),
    )


class FeatureCreditPrice(Base):
    """What one use of a feature costs in bamboo. No row: not for sale with
    bamboo. Keys are the closed registry in services/billing/features.py,
    checked by the panel at save time."""
    __tablename__ = "feature_credit_prices"
    feature_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)


LOT_SOURCES = ("welcome", "free_monthly", "plan", "purchase", "grant",
               "legacy", "refund", "referral")


class CreditLot(Base):
    """A batch of bamboo with its own expiry. `remaining` is what is left of
    `amount`; `expires_at` NULL never expires. `ref` is the idempotency key
    for lots created by a one-off event (e.g. "welcome:<user>"), unique when
    set, and NULLs never collide.
    """
    __tablename__ = "credit_lots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    subscription_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    ref: Mapped[Optional[str]] = mapped_column(String(80), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        Index("credit_lots_user_expiry_idx", "user_id", "expires_at"),)


class CreditLotDebit(Base):
    """How much of one spend (a ledger row) was drawn from one lot, so a
    refund can put it back where it came from."""
    __tablename__ = "credit_lot_debits"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    ledger_entry_id: Mapped[str] = mapped_column(String(36), index=True)
    lot_id: Mapped[str] = mapped_column(String(36), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)


class PolicyJobCheckpoint(Base):
    """Small durable cursor for resumable periodic policy jobs (e.g. the
    monthly free-credit batch), so a restarted cron continues where it stopped."""
    __tablename__ = "policy_job_checkpoints"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    cursor: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
