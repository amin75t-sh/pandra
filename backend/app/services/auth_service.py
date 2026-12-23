#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auth orchestration: request an OTP, verify it, and resolve bearer tokens.

Holds the domain rules (rate limiting, expiry, attempt caps, user upsert,
token issuance). Persistence goes through AuthRepository; OTP primitives and the
SMS seam come from otp_service. User-facing messages are Persian, matching the
rest of the API.
"""
import logging
import secrets
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Optional

from backend.app.config import settings
from backend.app.errors import APIError, bad_request, sms_error, unauthorized, too_many_requests
from backend.app.models.auth import User
from backend.app.repositories.auth_repository import AuthRepository
from backend.app.schemas.auth import RequestOtpResponse, VerifyOtpResponse, UserPublic
from backend.app.services import otp_service
from backend.app.utils.phone import normalize_phone

log = logging.getLogger("auth")


def _utcnow() -> datetime:
    """Naive UTC. SQLite DateTime columns round-trip as naive, so all comparisons
    stay naive to avoid aware/naive TypeErrors."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _hash_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def profile_complete(user: User) -> bool:
    """Onboarding is finished: name + grade, and field only for high-school.

    Primary learners have no رشته; completeness is independent of the current
    feature flag/access, so existing primary profiles stay complete when V2 is
    switched off.
    """
    from backend.app.services.primary.access import normalize_primary_grade

    if not isinstance(user.display_name, str) or not user.display_name.strip():
        return False
    if normalize_primary_grade(user.grade) is not None:
        return True
    return (
        isinstance(user.grade, str) and bool(user.grade.strip())
        and isinstance(user.field, str) and bool(user.field.strip())
    )


def _user_public(user: User) -> UserPublic:
    is_complete = profile_complete(user)
    return UserPublic(id=user.id, phone=user.phone, display_name=user.display_name,
                      grade=user.grade, field=user.field, is_complete=is_complete,
                      created_at=user.created_at)


class AuthService:
    def __init__(self, repo: AuthRepository):
        self.repo = repo

    # ---- request otp --------------------------------------------------------
    def request_otp(self, raw_phone: str) -> RequestOtpResponse:
        phone = self._normalize(raw_phone)
        now = _utcnow()
        since = now - timedelta(hours=1)
        if self.repo.count_recent_otps(phone, since) >= settings.OTP_MAX_PER_HOUR:
            raise too_many_requests("درخواست‌های زیادی ارسال شده. کمی بعد دوباره تلاش کنید.",
                                     code="OTP_RATE_LIMITED")

        code = otp_service.generate_code()
        expires_at = now + timedelta(seconds=settings.OTP_TTL_SECONDS)
        self.repo.create_otp(phone=phone, code_hash=otp_service.hash_code(code),
                             expires_at=expires_at)
        self.repo.commit()
        try:
            otp_service.get_sms_sender().send(phone, code)
        except otp_service.SmsSendError as exc:
            # the row stays and counts toward the hourly limit, so a dead
            # provider can't be hammered through this endpoint
            raise sms_error(str(exc))
        log.info("otp_requested phone=%s", phone)
        # never echo the code once a real SMS goes out, whatever OTP_DEV_MODE says
        expose = settings.OTP_DEV_MODE and settings.OTP_SENDER == "dev_log"
        return RequestOtpResponse(
            sent=True,
            expires_in=settings.OTP_TTL_SECONDS,
            dev_code=code if expose else None,
        )

    # ---- verify otp ---------------------------------------------------------
    def verify_otp(self, raw_phone: str, code: str) -> VerifyOtpResponse:
        phone = self._normalize(raw_phone)
        now = _utcnow()
        otp = self.repo.latest_active_otp(phone)
        if otp is None:
            raise bad_request("کد تأییدی برای این شماره یافت نشد. دوباره درخواست دهید.",
                              {"field": "code"})
        if _as_naive(otp.expires_at) < now:
            raise bad_request("کد منقضی شده است. کد جدید درخواست کنید.", {"field": "code"})
        if (otp.attempts or 0) >= settings.OTP_MAX_ATTEMPTS:
            raise bad_request("تعداد تلاش‌های نادرست بیش از حد مجاز است. کد جدید درخواست کنید.",
                              {"field": "code"})
        if not otp_service.verify_code(str(code), otp.code_hash):
            self.repo.increment_otp_attempts(otp)
            self.repo.commit()
            raise unauthorized("کد وارد شده نادرست است.", code="INVALID_OTP")

        # success — burn the code, upsert the user, issue a token
        self.repo.mark_otp_consumed(otp, now)
        user = self.repo.get_user_by_phone(phone)
        is_new = user is None
        if is_new:
            user = self.repo.create_user(phone)
        self.repo.touch_last_login(user, now)
        token = self._issue_token(user.id, now)
        if is_new:
            # Welcome bamboo only after identity is verified; written in this
            # same transaction (no commit inside) and idempotent by ref, so a
            # later access-path check can complete a partial grant safely.
            try:
                from backend.app.services.billing.free_credit_policy import (
                    grant_welcome)
                grant_welcome(self.repo.db, user, now=now, commit=False)
            except Exception:  # noqa: BLE001 - signup must not fail on credit
                log.exception("auth: welcome grant failed user=%s", user.id)
        self.repo.commit()
        log.info("otp_verified phone=%s user=%s new=%s", phone, user.id, is_new)
        return VerifyOtpResponse(token=token, is_new_user=is_new, user=_user_public(user))

    # ---- token resolution (auth dependency) --------------------------------
    def resolve_token(self, token: Optional[str]) -> Optional[User]:
        if not token:
            return None
        row = self.repo.get_token_by_hash(_hash_token(token))
        if row is None or _as_naive(row.expires_at) < _utcnow():
            return None
        user = self.repo.get_user(row.user_id)
        if user is None or not user.is_active:
            return None
        return user

    def update_profile(self, user: User, *, display_name: Optional[str],
                       grade: str, field: Optional[str]) -> UserPublic:
        from ai.config.grades import normalize_grade
        from backend.app.services.primary.access import normalize_primary_grade

        grade_clean = (grade or "").strip()
        if not grade_clean:
            raise APIError(422, "VALIDATION_ERROR", "پایه تحصیلی الزامی است.",
                           {"field": "grade"})
        primary_grade = normalize_primary_grade(grade_clean)
        if primary_grade is not None:
            stored_grade = grade_clean
            stored_field = None  # رشته is always cleared on primary grades
        else:
            hs_grade = normalize_grade(grade_clean)
            if hs_grade not in ("10", "11", "12"):
                raise APIError(422, "INVALID_GRADE", "پایه تحصیلی نامعتبر است.",
                               {"field": "grade"})
            field_clean = (field or "").strip() if field is not None else ""
            if not field_clean:
                raise APIError(422, "VALIDATION_ERROR",
                               "رشته تحصیلی برای پایه دبیرستان الزامی است.",
                               {"field": "field"})
            stored_grade = grade_clean
            stored_field = field_clean

        if display_name is not None:
            dn = display_name.strip()
            if not dn:
                raise APIError(422, "VALIDATION_ERROR", "نام نمایشی الزامی است.",
                               {"field": "display_name"})
        else:
            dn = user.display_name
        self.repo.update_profile(
            user, display_name=dn, grade=stored_grade, field=stored_field)
        self.repo.commit()
        return _user_public(user)

    # ---- helpers ------------------------------------------------------------
    def _issue_token(self, user_id: str, now: datetime) -> str:
        token = secrets.token_urlsafe(32)
        expires_at = now + timedelta(seconds=settings.AUTH_TOKEN_TTL_SECONDS)
        self.repo.create_token(user_id=user_id, token_hash=_hash_token(token),
                               expires_at=expires_at)
        return token

    def _normalize(self, raw_phone: str) -> str:
        try:
            return normalize_phone(raw_phone)
        except ValueError:
            raise bad_request("شماره موبایل نامعتبر است.", {"field": "phone"})
