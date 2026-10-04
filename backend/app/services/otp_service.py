#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OTP domain helpers: code generation, hashing, and the SMS delivery seam.

``OTP_SENDER`` picks the delivery backend: ``dev_log`` logs the code and never
sends; ``farazsms`` sends it through FarazSMS / IranPayamak's pattern API.
"""
import hmac
import json
import logging
import secrets
import urllib.request
from hashlib import sha256
from typing import Protocol
from urllib.error import HTTPError, URLError

from backend.app.config import settings

log = logging.getLogger("auth.otp")


# ---- delivery seam ----------------------------------------------------------
class SmsSender(Protocol):
    def send(self, phone: str, code: str) -> None: ...


class SmsSendError(RuntimeError):
    """The provider did not accept the message. The text is diagnostic detail
    for the log, never shown to the learner."""


class DevLogSender:
    """Dev sender — logs the code instead of sending an SMS."""

    def send(self, phone: str, code: str) -> None:
        log.info("DEV OTP for %s: %s", phone, code)


def to_local_mobile(phone: str) -> str:
    """``+989xxxxxxxxx`` (normalize_phone's form) -> ``09xxxxxxxxx``, the only
    recipient format FarazSMS accepts (``^09\\d{9}$``)."""
    if phone.startswith("+98"):
        return "0" + phone[3:]
    return phone


class FarazSmsSender:
    """FarazSMS / IranPayamak pattern send (docs.farazsms.com).

    Pattern sends are the provider's OTP path: delivered at once, never queued
    for operator approval — unless a variable value is longer than the length
    declared on the pattern in the panel, in which case the provider still
    answers ``success`` but holds the SMS for human approval. Keep the pattern
    variable at least OTP_LENGTH digits long.

    Plain ``urllib`` against the REST endpoint, the way push/fcm.py talks to
    FCM, rather than the ``farazsms`` SDK for one POST.
    """

    URL = "https://api.iranpayamak.com/ws/v1/sms/pattern"

    def __init__(self, *, api_key: str, pattern_code: str, line_number: str,
                 pattern_var: str = "code", timeout: int = 15):
        self._api_key = api_key
        self._pattern_code = pattern_code
        self._line_number = line_number
        self._pattern_var = pattern_var
        self._timeout = timeout

    def build_body(self, phone: str, code: str) -> dict:
        # `schedule` is left out on purpose: present, it queues the send
        return {
            "code": self._pattern_code,
            "recipient": to_local_mobile(phone),
            "attributes": {self._pattern_var: code},
            "line_number": self._line_number,
            "number_format": "english",
        }

    def send(self, phone: str, code: str) -> None:
        payload = json.dumps(self.build_body(phone, code)).encode("utf-8")
        request = urllib.request.Request(
            self.URL, data=payload, method="POST",
            headers={"Api-Key": self._api_key,
                     "Content-Type": "application/json",
                     "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = _read_json(response.read())
        except HTTPError as exc:
            # 400 = business-rule failure (reason in the body), 401 = bad key,
            # 429 = past the 60 req/min throttle
            detail = _message(_read_json(exc.read()))
            raise SmsSendError(f"farazsms HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise SmsSendError(f"farazsms unreachable: {exc}") from exc

        # a 2xx alone is not success: the API reports failures in `status`
        if body.get("status") != "success":
            raise SmsSendError(f"farazsms rejected: {_message(body)}")
        # log the send-request id (traceable in the panel), never the code
        log.info("farazsms pattern sent phone=%s request=%s", phone, body.get("data"))


def _read_json(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _message(body: dict) -> str:
    # the docs use both `message` and `messages` (string, list, or field map)
    return str(body.get("message") or body.get("messages") or body or "no body")


def get_sms_sender() -> SmsSender:
    """Select the configured sender.

    ``farazsms`` fails closed: missing credentials raise instead of quietly
    falling back to dev_log, which would accept logins nobody receives SMS for.
    """
    if settings.OTP_SENDER == "farazsms":
        missing = [name for name in ("FARAZSMS_API_KEY", "FARAZSMS_PATTERN_CODE",
                                     "FARAZSMS_LINE_NUMBER")
                   if not getattr(settings, name)]
        if missing:
            raise SmsSendError(f"OTP_SENDER=farazsms but {', '.join(missing)} not set")
        return FarazSmsSender(api_key=settings.FARAZSMS_API_KEY,
                              pattern_code=settings.FARAZSMS_PATTERN_CODE,
                              line_number=settings.FARAZSMS_LINE_NUMBER,
                              pattern_var=settings.FARAZSMS_PATTERN_VAR,
                              timeout=settings.FARAZSMS_TIMEOUT_SECONDS)
    if settings.OTP_SENDER != "dev_log":
        log.warning("unknown OTP_SENDER=%r, falling back to dev_log", settings.OTP_SENDER)
    return DevLogSender()


# ---- code generation + hashing ---------------------------------------------
def generate_code(length: int | None = None) -> str:
    """Random numeric code of ``length`` digits, never starting with 0.

    The FarazSMS pattern variable is typed ``int``, which would drop a leading
    zero: the SMS would read 1234 for a stored 01234 and never verify.
    """
    n = length or settings.OTP_LENGTH
    lower = 10 ** (n - 1)
    return str(lower + secrets.randbelow(10 ** n - lower))


def hash_code(code: str) -> str:
    """Hash an OTP code for at-rest storage (codes are low-entropy but short-lived)."""
    return sha256(code.encode("utf-8")).hexdigest()


def verify_code(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_code(code), code_hash)
