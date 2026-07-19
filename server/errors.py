"""Uniform error envelope shared with the frontend.

The client (`front/curve/src/shared/api/client.ts`) unwraps responses of shape::

    {"error": {"code": "...", "message": "...", "details": {...}}}

so every failure path raises :class:`ApiError` and the app factory translates
it into this JSON. Messages are Persian to match the UI.
"""
from __future__ import annotations

from typing import Any

from flask import jsonify


class ApiError(Exception):
    """An HTTP-facing error carrying a stable ``code`` + Persian ``message``."""

    status: int = 400
    code: str = "BAD_REQUEST"

    def __init__(self, message: str, *, code: str | None = None, status: int | None = None, details: dict[str, Any] | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        self.message = message
        self.details = details or {}


def _err(code: str, message: str, status: int, details: dict[str, Any] | None = None) -> ApiError:
    return ApiError(message, code=code, status=status, details=details or {})


# ── factories ────────────────────────────────────────────────────────────────
def bad_request(message: str = "درخواست نامعتبر است.", details: dict | None = None) -> ApiError:
    return _err("BAD_REQUEST", message, 400, details)


def unauthorized(message: str = "برای دسترسی ابتدا وارد شوید.") -> ApiError:
    return _err("UNAUTHORIZED", message, 401)


def invalid_token(message: str = "نشست شما معتبر نیست؛ دوباره وارد شوید.") -> ApiError:
    return _err("INVALID_TOKEN", message, 401)


def invalid_otp(message: str = "کد وارد شده نادرست است.") -> ApiError:
    return _err("INVALID_OTP", message, 401)


def otp_rate_limited(message: str = "تعداد درخواست کد بیش از حد مجاز است. کمی بعد تلاش کنید.") -> ApiError:
    return _err("OTP_RATE_LIMITED", message, 429)


def not_found(message: str = "موردی یافت نشد.") -> ApiError:
    return _err("NOT_FOUND", message, 404)


def error_response(err: ApiError):
    return jsonify({"error": {"code": err.code, "message": err.message, "details": err.details}}), err.status
