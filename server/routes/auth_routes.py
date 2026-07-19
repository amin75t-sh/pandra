"""Auth endpoints — the three-route contract the frontend's `authApi.ts` calls.

  POST /api/auth/request-otp   {phone}            -> {sent, expires_in, dev_code?}
  POST /api/auth/verify-otp    {phone, code}      -> {token, is_new_user, user}
  GET  /api/auth/me            Bearer <token>     -> UserPublic
"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..auth import auth_required, create_otp, issue_token, normalize_phone, verify_otp
from ..config import settings
from ..db import SessionLocal
from ..errors import ApiError, bad_request
from ..models import User
from ..serialize import user_public
from ..services.seeding import seed_user
from sqlalchemy import select

bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise bad_request("بدنهٔ درخواست باید JSON باشد.")
    return data


@bp.post("/request-otp")
def request_otp():
    body = _json_body()
    phone = body.get("phone")
    try:
        phone = normalize_phone(phone or "")
    except ValueError as exc:
        raise bad_request(str(exc))
    db = SessionLocal()
    try:
        code = create_otp(db, phone)
    finally:
        db.close()
    resp = {"sent": True, "expires_in": settings.otp_ttl_seconds}
    if settings.otp_dev_mode:
        # Echo the code so the OTP page can display it during development.
        resp["dev_code"] = code
    return jsonify(resp)


@bp.post("/verify-otp")
def verify():
    body = _json_body()
    try:
        phone = normalize_phone(body.get("phone") or "")
    except ValueError as exc:
        raise bad_request(str(exc))
    code = (body.get("code") or "").strip()
    if not code:
        raise bad_request("کد را وارد کنید.")
    db = SessionLocal()
    try:
        # Determine new-vs-existing before verify consumes the OTP.
        existed = db.execute(select(User).where(User.phone == phone)).scalars().first() is not None
        user = verify_otp(db, phone, code)
        token = issue_token(db, user)
        # First-time users get a starter roadmap + notifications.
        if not existed:
            seed_user(db, user)
        # Serialize while the session is still open (avoids DetachedInstanceError).
        public = user_public(user)
    finally:
        db.close()
    return jsonify({"token": token, "is_new_user": not existed, "user": public})


@bp.get("/me")
@auth_required
def me():
    return jsonify(user_public(g.user))
