#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Consistent error JSON shape + a small APIError exception."""
from fastapi import Request
from fastapi.responses import JSONResponse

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
def llm_error(message: str): return APIError(502, "LLM_PROVIDER_ERROR", message)
def retriever_error(message: str): return APIError(503, "RETRIEVER_UNAVAILABLE", message)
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
