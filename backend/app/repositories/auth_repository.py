#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for auth: users, OTP codes, and bearer tokens.

Pure persistence — no domain logic. Constructed per-request with a Session,
mirroring RoadmapRepository.
"""
from datetime import datetime
from typing import Optional
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from backend.app.models.auth import User, OtpCode, AuthToken


class AuthRepository:
    def __init__(self, db: Session):
        self.db = db

    def commit(self) -> None:
        """Commit the current unit of work (the service orchestrates writes)."""
        self.db.commit()

    # ---- users --------------------------------------------------------------
    def get_user_by_phone(self, phone: str) -> Optional[User]:
        return self.db.execute(
            select(User).where(User.phone == phone)).scalar_one_or_none()

    def create_user(self, phone: str) -> User:
        user = User(phone=phone)
        self.db.add(user)
        self.db.flush()  # assign user.id
        return user

    def touch_last_login(self, user: User, when: datetime) -> None:
        user.last_login_at = when
        self.db.add(user)

    def get_user(self, user_id: str) -> Optional[User]:
        return self.db.get(User, user_id)

    def update_profile(self, user: User, *, display_name: Optional[str],
                       grade: str, field: Optional[str]) -> None:
        user.display_name = display_name
        user.grade = grade
        user.field = field
        self.db.add(user)

    # ---- otp codes ----------------------------------------------------------
    def create_otp(self, *, phone: str, code_hash: str, expires_at: datetime) -> OtpCode:
        otp = OtpCode(phone=phone, code_hash=code_hash, expires_at=expires_at)
        self.db.add(otp)
        self.db.flush()
        return otp

    def latest_active_otp(self, phone: str) -> Optional[OtpCode]:
        """Most recent not-yet-consumed code for the phone."""
        return self.db.execute(
            select(OtpCode)
            .where(OtpCode.phone == phone, OtpCode.consumed_at.is_(None))
            .order_by(OtpCode.created_at.desc())
        ).scalars().first()

    def mark_otp_consumed(self, otp: OtpCode, when: datetime) -> None:
        otp.consumed_at = when
        self.db.add(otp)

    def increment_otp_attempts(self, otp: OtpCode) -> None:
        otp.attempts = (otp.attempts or 0) + 1
        self.db.add(otp)

    def count_recent_otps(self, phone: str, since: datetime) -> int:
        return self.db.execute(
            select(func.count()).select_from(OtpCode)
            .where(OtpCode.phone == phone, OtpCode.created_at >= since)
        ).scalar_one()

    # ---- tokens -------------------------------------------------------------
    def create_token(self, *, user_id: str, token_hash: str,
                     expires_at: datetime) -> AuthToken:
        tok = AuthToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
        self.db.add(tok)
        self.db.flush()
        return tok

    def get_token_by_hash(self, token_hash: str) -> Optional[AuthToken]:
        return self.db.execute(
            select(AuthToken).where(AuthToken.token_hash == token_hash)
        ).scalar_one_or_none()
