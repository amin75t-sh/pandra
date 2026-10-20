#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Referral codes and claim rules (docs/superpowers/specs/2026-10-20-referral-design.md).

A student shares a 6-char code; a new student types it during onboarding and
`claim` links the two. Rewards are paid elsewhere (later methods of this service).
"""
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.referral import Referral, ReferralCode
from backend.app.services.auth_service import _as_naive, profile_complete

ACTIVATION_LEVEL = 2
ACTIVATION_REWARD = 30
SUBSCRIBE_REWARD = 50
MONTHLY_ACTIVATION_CAP = 10
CLAIM_WINDOW_DAYS = 7
# no 0/O/1/I/L: codes get read aloud and typed by hand
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
REAL_GATEWAYS = ("zarinpal", "bazaar", "myket")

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
