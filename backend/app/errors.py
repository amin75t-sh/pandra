#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Consistent error JSON shape + a small APIError exception."""
from fastapi import Request
from fastapi.responses import JSONResponse
import logging

_log = logging.getLogger("api.errors")

class APIError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}

def api_error_response(status_code: int, code: str, message: str, details: dict | None = None):
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details or {}}})

async def api_error_handler(_: Request, exc: APIError):
    return api_error_response(exc.status_code, exc.code, exc.message, exc.details)

# common factories
def not_found(code: str, message: str): return APIError(404, code, message)
def bad_request(message: str, details=None): return APIError(400, "BAD_REQUEST", message, details)
def conflict(code: str, message: str, details: dict | None = None) -> APIError:
    return APIError(409, code, message, details)
def unauthorized(message: str, code: str = "UNAUTHORIZED"): return APIError(401, code, message)
def forbidden(code: str, message: str): return APIError(403, code, message)
# ---- provider failures (PRD I-06) --------------------------------------------
# What a learner is shown when a provider or the retriever fails. The argument the
# helpers below receive is DIAGNOSTIC DETAIL — typically f"...: {e}", which can
# carry upstream hostnames, key prefixes or a model's raw output. It is logged
# here and never put into the response body; the app renders this copy instead.
USER_MESSAGES = {
    "LLM_PROVIDER_ERROR": "ساخت پاسخ با خطا روبه‌رو شد. لطفاً دوباره تلاش کنید.",
    "RETRIEVER_UNAVAILABLE": "دسترسی به کتاب‌ها موقتاً ممکن نیست. لطفاً کمی بعد دوباره تلاش کنید.",
    "INTERNAL": "خطای غیرمنتظره‌ای رخ داد. لطفاً دوباره تلاش کنید.",
    "SMS_PROVIDER_ERROR": "ارسال پیامک با خطا روبه‌رو شد. لطفاً کمی بعد دوباره تلاش کنید.",
}


def _provider_error(status: int, code: str, detail: str,
                    user_message: str | None) -> APIError:
    _log.warning("%s: %s", code, detail)
    return APIError(status, code, user_message or USER_MESSAGES[code])


def llm_error(detail: str, user_message: str | None = None) -> APIError:
    return _provider_error(502, "LLM_PROVIDER_ERROR", detail, user_message)
def retriever_error(detail: str, user_message: str | None = None) -> APIError:
    return _provider_error(503, "RETRIEVER_UNAVAILABLE", detail, user_message)
def sms_error(detail: str) -> APIError:
    return _provider_error(502, "SMS_PROVIDER_ERROR", detail, None)
def service_busy(message: str): return APIError(503, "SERVICE_BUSY", message)
def rate_limited(message: str): return APIError(429, "LLM_RATE_LIMITED", message)
def too_many_requests(message: str, code: str = "TOO_MANY_REQUESTS"): return APIError(429, code, message)

# --- paywall -----------------------------------------------------------------
# 402, never 429: the frontend's isRetryable() marks 429 retryable and apiRetry
# would hammer a wall that will not move until tomorrow, and a quota 429 would be
# indistinguishable from the upstream LLM's real one.
def plan_required(message: str, details: dict | None = None):
    return APIError(402, "PLAN_REQUIRED", message, details)

def quota_exceeded(message: str, details: dict | None = None):
    return APIError(402, "QUOTA_EXCEEDED", message, details)
