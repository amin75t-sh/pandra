"""Auth core: phone normalization, OTP lifecycle, opaque bearer tokens, and the
``@auth_required`` decorator. Mirrors the contract the frontend's
``client.ts`` / ``authApi.ts`` expect (Persian digits accepted, canonical
``+989xxxxxxxxx`` phone, sha256-hashed tokens).
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import current_app, g, request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .errors import invalid_otp, invalid_token, otp_rate_limited
from .models import AuthToken, OtpCode, User

_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"


def _to_ascii_digits(value: str) -> str:
    out = []
    for ch in value:
        fa = _FA_DIGITS.find(ch)
        if fa >= 0:
            out.append(str(fa))
            continue
        ar = _AR_DIGITS.find(ch)
        if ar >= 0:
            out.append(str(ar))
            continue
        out.append(ch)
    return "".join(out)


def normalize_phone(raw: str) -> str:
    """Canonicalize an Iranian mobile number to ``+989xxxxxxxxx``.

    Accepts Persian/Arabic-Indic digits and ``0`` / ``00`` / ``+`` / ``98``
    prefixes — exactly what the frontend's ``normalizePhone`` accepts.
    """
    if not raw:
        raise ValueError("شماره تلفن خالی است.")
    s = _to_ascii_digits(str(raw)).strip()
    if s.startswith("00"):
        s = s[2:]
    digits = re.sub(r"\D", "", s)
    if digits.startswith("98"):
        national = digits[2:]
    elif digits.startswith("0"):
        national = digits[1:]
    else:
        national = digits
    if not re.fullmatch(r"9\d{9}", national):
        raise ValueError("شماره موبایل معتبر نیست.")
    return "+98" + national


# ── OTP ──────────────────────────────────────────────────────────────────────
def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def generate_code() -> str:
    """Random zero-padded n-digit code (n from settings)."""
    n = settings.otp_length
    return str(secrets.randbelow(10 ** n)).zfill(n)


def create_otp(db: Session, phone: str) -> str:
    """Issue an OTP for ``phone`` after rate-limiting; returns the raw code."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(hours=1)
    recent = db.execute(
        select(OtpCode).where(OtpCode.phone == phone, OtpCode.created_at >= cutoff)
    ).scalars().all()
    if len(recent) >= settings.otp_max_per_hour:
        raise otp_rate_limited()

    code = generate_code()
    db.add(
        OtpCode(
            phone=phone,
            code_hash=_hash_code(code),
            expires_at=now + timedelta(seconds=settings.otp_ttl_seconds),
        )
    )
    db.commit()
    return code


def verify_otp(db: Session, phone: str, code: str) -> User:
    """Consume a valid OTP and return the (upserted) user, else raise."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = db.execute(
        select(OtpCode)
        .where(OtpCode.phone == phone, OtpCode.consumed_at.is_(None))
        .order_by(OtpCode.created_at.desc())
        .limit(1)
    ).scalars().first()

    if row is None:
        raise invalid_otp("کدی برای این شماره صادر نشده است.")

    if row.expires_at < now:
        raise invalid_otp("کد منقضی شده است. کد جدید درخواست کنید.")

    if row.attempts >= settings.otp_max_attempts:
        row.consumed_at = now  # burn it
        db.commit()
        raise invalid_otp("تعداد تلاش‌ها بیش از حد مجاز بود.")

    if not hmac.compare_digest(row.code_hash, _hash_code(code or "")):
        row.attempts += 1
        db.commit()
        raise invalid_otp()

    row.consumed_at = now
    user = db.execute(select(User).where(User.phone == phone)).scalars().first()
    is_new = user is None
    if is_new:
        user = User(phone=phone)
        db.add(user)
        db.flush()
    user.last_login_at = now
    db.commit()
    return user


# ── Tokens ───────────────────────────────────────────────────────────────────
def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_token(db: Session, user: User) -> str:
    raw = secrets.token_urlsafe(32)
    db.add(
        AuthToken(
            token_hash=_hash_token(raw),
            user_id=user.id,
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None)
            + timedelta(seconds=settings.auth_token_ttl_seconds),
        )
    )
    db.commit()
    return raw


def resolve_token(db: Session, raw: str) -> User:
    row = db.execute(
        select(AuthToken).where(AuthToken.token_hash == _hash_token(raw))
    ).scalars().first()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if row is None or row.expires_at < now or not row.user.is_active:
        raise invalid_token()
    return row.user


# ── Decorator ────────────────────────────────────────────────────────────────
def auth_required(fn):
    """Require a valid ``Authorization: Bearer <token>``; attaches ``g.user``."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.lower().startswith("bearer "):
            raise invalid_token()
        raw = header.split(" ", 1)[1].strip()
        if not raw:
            raise invalid_token()
        db: Session = SessionLocal()
        try:
            g.user = resolve_token(db, raw)
            g.db = db
            return fn(*args, **kwargs)
        finally:
            db.close()

    return wrapper


def get_request_db() -> Session:
    """Return the request-scoped DB session (opened by @auth_required)."""
    db: Session | None = getattr(g, "db", None)
    if db is None:
        # Routes that don't need auth can still get a session lazily.
        db = SessionLocal()
        g.db = db
        current_app.teardown_appcontext(lambda exc: db.close())
    return db
