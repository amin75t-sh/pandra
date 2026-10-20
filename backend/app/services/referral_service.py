#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Referral codes and claim rules (docs/superpowers/specs/2026-10-20-referral-design.md).

A student shares a 6-char code; a new student types it during onboarding and
`claim` links the two. The rewards are paid by two hooks that run inside other
services' transactions and never commit: `on_level_reached` (ProgressService.
award) and `on_plan_paid` (BillingService.settle). Every grant goes through
`CreditService.add_granted_lot`, so a ref per invitee makes each reward
once-ever, however often the hook fires.
"""
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.billing import Payment
from backend.app.models.notification import Notification
from backend.app.models.referral import Referral, ReferralCode
from backend.app.services.auth_service import _as_naive, profile_complete
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.windows import (
    _local_midnight_utc, jalali_month_bounds, tehran_today)

ACTIVATION_LEVEL = 2
ACTIVATION_REWARD = 30
SUBSCRIBE_REWARD = 50
MONTHLY_ACTIVATION_CAP = 10
CLAIM_WINDOW_DAYS = 7
# no 0/O/1/I/L: codes get read aloud and typed by hand
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
REAL_GATEWAYS = ("zarinpal", "bazaar", "myket")
LOT_SOURCE = "referral"
NOTIFICATION_TYPE = "referral_reward"

_INVITER_ACTIVATED = "یکی از دوست‌هات به سطح ۲ رسید. ۳۰ بامبو گرفتی."
_INVITER_SUBSCRIBED = "یکی از دوست‌هات اشتراک خرید. ۵۰ بامبو گرفتی."
_INVITEE_ACTIVATED = "به سطح ۲ رسیدی و ۳۰ بامبوی هدیهٔ دعوت گرفتی."

_CODE_ATTEMPTS = 5


def normalize_code(raw: str) -> str:
    return (raw or "").strip().upper()


def _error(code: str, message: str) -> APIError:
    return APIError(400, code, message)


def _invalid() -> APIError:
    return _error("REFERRAL_INVALID", "این کد معرف پیدا نشد.")


def _self() -> APIError:
    return _error("REFERRAL_SELF", "نمی‌تونی کد خودت رو وارد کنی.")


def _not_eligible() -> APIError:
    return _error("REFERRAL_NOT_ELIGIBLE", "کد معرف فقط موقع ثبت‌نام قابل استفاده‌ست.")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ReferralService:
    def __init__(self, db: Session):
        self.db = db

    def code_for(self, user_id: str) -> str:
        """The user's share code, created on first ask. Flushes, never commits."""
        existing = self.db.get(ReferralCode, user_id)
        if existing is not None:
            return existing.code
        for _ in range(_CODE_ATTEMPTS):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            try:
                # savepoint, so a code collision doesn't roll back the caller's work
                with self.db.begin_nested():
                    self.db.add(ReferralCode(user_id=user_id, code=code))
                    self.db.flush()
                return code
            except IntegrityError:
                # a concurrent request may have created this user's code instead
                self.db.expire_all()
                existing = self.db.get(ReferralCode, user_id)
                if existing is not None:
                    return existing.code
        raise RuntimeError("could not allocate a referral code")

    def _validate(self, user: User, raw_code: str) -> tuple[str, str, Optional[Referral]]:
        """Shared by check/claim. Returns (code, inviter_id, existing claim of the
        SAME code or None); raises for everything else."""
        code = normalize_code(raw_code)
        row = self.db.scalar(select(ReferralCode).where(ReferralCode.code == code))
        if row is None:
            raise _invalid()
        if row.user_id == user.id:
            raise _self()
        current = self.db.scalar(select(Referral).where(Referral.invitee_id == user.id))
        if current is not None:
            # a retried submit with the same code is a no-op, even if the profile
            # has been completed in between; any other code is too late
            if current.code == code:
                return code, row.user_id, current
            raise _not_eligible()
        created = _as_naive(user.created_at)
        window_start = _utcnow() - timedelta(days=CLAIM_WINDOW_DAYS)
        if profile_complete(user) or created is None or created <= window_start:
            raise _not_eligible()
        return code, row.user_id, None

    def check(self, user: User, raw_code: str) -> None:
        """Raise the APIError claim would raise; writes nothing."""
        self._validate(user, raw_code)

    def claim(self, user: User, raw_code: str) -> Referral:
        code, inviter_id, current = self._validate(user, raw_code)
        if current is not None:
            return current
        ref = Referral(inviter_id=inviter_id, invitee_id=user.id, code=code)
        self.db.add(ref)
        try:
            self.db.commit()
        except IntegrityError:
            # lost a race with a parallel submit of the same user
            self.db.rollback()
            current = self.db.scalar(select(Referral).where(Referral.invitee_id == user.id))
            if current is not None and current.code == code:
                return current
            raise _not_eligible()
        return ref

    # ---- rewards ------------------------------------------------------------
    def _referral_of(self, invitee_id: str) -> Optional[Referral]:
        return self.db.scalar(select(Referral).where(Referral.invitee_id == invitee_id))

    def _grant(self, user_id: str, amount: int, ref: str, title: str, kind: str) -> bool:
        """One referral lot plus its notification. The notification is added
        only when the lot is new, so a replayed hook never notifies twice."""
        if not CreditService(self.db).add_granted_lot(user_id, LOT_SOURCE, amount, ref):
            return False
        self.db.add(Notification(user_id=user_id, type=NOTIFICATION_TYPE, title=title,
                                 payload={"kind": kind, "bamboo": amount}))
        return True

    def _rewarded_this_month(self, inviter_id: str) -> int:
        """Inviter activation rewards paid in the current Jalali month (Tehran
        calendar). `activated_at` is naive UTC, so the bounds are too."""
        start, end = jalali_month_bounds(tehran_today())
        lo, hi = _local_midnight_utc(start), _local_midnight_utc(end + timedelta(days=1))
        return self.db.scalar(
            select(func.count()).select_from(Referral).where(
                Referral.inviter_id == inviter_id,
                Referral.inviter_activation_rewarded.is_(True),
                Referral.activated_at >= lo, Referral.activated_at < hi)) or 0

    def on_level_reached(self, user_id: str, prev_level: int, new_level: int) -> None:
        """Activation: the invitee crossed level 2 (a jump 1 -> 3 counts too).
        Pays the invitee 30 and, under the inviter's monthly cap, the inviter
        30. Once per invitee: `activated_at` gates it, the refs back that up.
        Does NOT commit: runs inside ProgressService.award's transaction."""
        if not (prev_level < ACTIVATION_LEVEL <= new_level):
            return
        ref = self._referral_of(user_id)
        if ref is None or ref.activated_at is not None:
            return
        # counted before this row changes, so it never counts itself
        under_cap = self._rewarded_this_month(ref.inviter_id) < MONTHLY_ACTIVATION_CAP
        ref.activated_at = _utcnow()
        self._grant(user_id, ACTIVATION_REWARD, f"referral:activate:invitee:{user_id}",
                    _INVITEE_ACTIVATED, "activation")
        # past the cap the inviter's 30 is withheld for good, not deferred
        if under_cap and self._grant(
                ref.inviter_id, ACTIVATION_REWARD, f"referral:activate:inviter:{user_id}",
                _INVITER_ACTIVATED, "activation"):
            ref.inviter_activation_rewarded = True
        self.db.flush()

    def on_plan_paid(self, payment: Payment) -> None:
        """First paid plan: the inviter gets 50, outside the monthly cap. Called
        on every plan settle (renewals and store re-verifies included). Only
        the invitee's first paid real-gateway plan Payment counts: an earlier
        one (paid before the code was claimed) makes this a renewal. The
        per-invitee ref makes it pay once ever. Mock payments and bamboo packs
        never count. Does NOT commit: runs inside BillingService.settle, whose
        caller commits."""
        if not payment.plan_id or payment.gateway not in REAL_GATEWAYS:
            return
        ref = self._referral_of(payment.user_id)
        if ref is None:
            return
        if ref.subscribed_at is None:
            ref.subscribed_at = _utcnow()
        # `payment` is still pending here (settle marks it paid afterwards), so
        # any paid match is an earlier purchase
        earlier = self.db.scalar(
            select(Payment.id).where(
                Payment.user_id == payment.user_id, Payment.id != payment.id,
                Payment.plan_id.is_not(None), Payment.gateway.in_(REAL_GATEWAYS),
                Payment.status == "paid").limit(1))
        if earlier is not None:
            self.db.flush()
            return
        self._grant(ref.inviter_id, SUBSCRIBE_REWARD,
                    f"referral:subscribe:inviter:{payment.user_id}",
                    _INVITER_SUBSCRIBED, "subscription")
        self.db.flush()
