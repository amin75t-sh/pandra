#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OTP domain helpers: code generation, hashing, and the SMS delivery seam.

The ``SmsSender`` interface is the single place a real SMS provider drops in
later; today only ``DevLogSender`` exists (logs the code, never sends).
"""
import hmac
import logging
import secrets
from hashlib import sha256
from typing import Protocol

from backend.app.config import settings

log = logging.getLogger("auth.otp")


# ---- delivery seam ----------------------------------------------------------
class SmsSender(Protocol):
    def send(self, phone: str, code: str) -> None: ...


class DevLogSender:
    """Dev sender — logs the code instead of sending an SMS."""

    def send(self, phone: str, code: str) -> None:
        log.info("DEV OTP for %s: %s", phone, code)


def get_sms_sender() -> SmsSender:
    """Select the configured sender. Extend here when adding a real provider."""
    # only "dev_log" exists today; anything else falls back to it with a warning
    if settings.OTP_SENDER != "dev_log":
        log.warning("unknown OTP_SENDER=%r, falling back to dev_log", settings.OTP_SENDER)
    return DevLogSender()


# ---- code generation + hashing ---------------------------------------------
def generate_code(length: int | None = None) -> str:
    """Random numeric code of ``length`` digits (zero-padded)."""
    n = length or settings.OTP_LENGTH
    upper = 10 ** n
    return str(secrets.randbelow(upper)).zfill(n)


def hash_code(code: str) -> str:
    """Hash an OTP code for at-rest storage (codes are low-entropy but short-lived)."""
    return sha256(code.encode("utf-8")).hexdigest()


def verify_code(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_code(code), code_hash)
