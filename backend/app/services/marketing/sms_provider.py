#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent marketing SMS seam (C1).

Never reuses the OTP sender. The default `simulated` provider records messages
in memory and never touches a real phone; an empty/"none" provider makes SMS
unavailable so activation of a campaign with SMS steps is refused. Provider
outcomes are separate from inbox/push outcomes, and sends are idempotent by the
delivery's idempotency key.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from backend.app.config import settings

ALLOWED_VARIABLES = {"لینک همدرس", "لینک طرح‌ها", "لغو"}
_LINK_VAR_RE = None


@dataclass
class SmsResult:
    status: str                 # "sent" | "timeout" | "failed"
    provider_message_id: Optional[str] = None
    error: Optional[str] = None


class SimulatedSmsProvider:
    """In-memory fake: deterministic ids, supports timeout simulation."""

    def __init__(self):
        self.sent: dict[str, dict] = {}
        self.fail_keys: set[str] = set()
        self.timeout_keys: set[str] = set()

    def send(self, phone: str, text: str, idempotency_key: str) -> SmsResult:
        if idempotency_key in self.fail_keys:
            return SmsResult("failed", error="simulated_failure")
        if idempotency_key in self.timeout_keys:
            # The provider MAY have accepted it; status() decides later.
            self.sent.setdefault(idempotency_key, {"phone": phone, "text": text,
                                                   "id": f"sim-{hashlib.sha1(idempotency_key.encode()).hexdigest()[:16]}"})
            return SmsResult("timeout", error="timeout")
        existing = self.sent.get(idempotency_key)
        if existing:
            return SmsResult("sent", provider_message_id=existing["id"])
        msg_id = f"sim-{hashlib.sha1(idempotency_key.encode()).hexdigest()[:16]}"
        self.sent[idempotency_key] = {"phone": phone, "text": text, "id": msg_id,
                                      "at": datetime.now(timezone.utc).isoformat()}
        return SmsResult("sent", provider_message_id=msg_id)

    def status(self, idempotency_key: str) -> str:
        return "sent" if idempotency_key in self.sent else "not_found"


_simulated = SimulatedSmsProvider()


def get_sms_provider():
    name = (settings.CAMPAIGN_SMS_PROVIDER or "").strip().lower()
    if name in ("simulated", "sim"):
        return _simulated
    return None


def get_simulated_provider() -> SimulatedSmsProvider:
    return _simulated


def sms_available() -> bool:
    return get_sms_provider() is not None


def signing_secret() -> str:
    return settings.CAMPAIGN_SMS_SIGNING_SECRET or ""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def sms_cancel_token(user_id: str) -> str:
    secret = signing_secret()
    if not secret:
        return ""
    uid = _b64(user_id.encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), f"cancel:{user_id}".encode("utf-8"),
                   hashlib.sha256).hexdigest()[:32]
    return f"{uid}.{sig}"


def verify_cancel_token(token: str) -> Optional[str]:
    secret = signing_secret()
    if not secret or not token or "." not in token:
        return None
    uid_b64, sig = token.rsplit(".", 1)
    try:
        user_id = _unb64(uid_b64).decode("utf-8")
    except Exception:  # noqa: BLE001
        return None
    expected = hmac.new(secret.encode("utf-8"), f"cancel:{user_id}".encode("utf-8"),
                        hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(expected, sig):
        return None
    return user_id


def link_base() -> str:
    return (settings.CAMPAIGN_LINK_BASE_URL or settings.PUBLIC_BASE_URL or "").rstrip("/")


def opt_out_url(user_id: str) -> str:
    token = sms_cancel_token(user_id)
    return f"{link_base()}/api/app/marketing/sms-opt-out?token={token}"


def render_campaign_text(text: str, user_id: str) -> str:
    base = link_base()
    out = (text or "")
    out = out.replace("{لینک همدرس}", f"{base}/app/tutor")
    out = out.replace("{لینک طرح‌ها}", f"{base}/app/plans")
    out = out.replace("{لغو}", opt_out_url(user_id))
    return out


def unresolved_variables(text: str) -> list[str]:
    import re
    return sorted(set(re.findall(r"\{([^{}]+)\}", text or "")) - ALLOWED_VARIABLES)


def template_errors(text: str, *, sms: bool) -> list[str]:
    errors = []
    unknown = unresolved_variables(text)
    if unknown:
        errors.append("متغیر حل‌نشده: " + "، ".join(unknown))
    if sms:
        if "{لغو}" not in (text or ""):
            errors.append("پیامک باید لینک لغو «{لغو}» داشته باشد.")
        if base_link_ok() is False:
            errors.append("آدرس پایهٔ لینک‌ها معتبر نیست.")
        if not signing_secret():
            errors.append("سازوکار امضای لغو پیامک پیکربندی نشده است.")
    return errors


def base_link_ok() -> bool:
    base = link_base()
    return base.startswith("http://") or base.startswith("https://")
