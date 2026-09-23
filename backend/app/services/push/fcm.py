#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sending through Firebase Cloud Messaging's HTTP v1 API.

Plain `urllib` against the REST endpoint, the way `gateways.py` talks to
Zarinpal, with `google-auth` only for the service-account access token —
rather than `firebase-admin`, which would pull gRPC and the Firestore client
into a service that needs one POST.

REACHABILITY. `fcm.googleapis.com` and `oauth2.googleapis.com` are Google
endpoints. Confirm the production host can actually reach both before relying
on this: an unreachable endpoint surfaces here as a URLError on every send,
which the panel reports as a failed push rather than silently dropping it.
"""
import json
import logging
import urllib.request
from dataclasses import dataclass
from typing import Optional
from urllib.error import HTTPError, URLError

log = logging.getLogger("push")

_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"

# Must match PushNotifications.CHANNEL_ID and the manifest's
# default_notification_channel_id in the Android app.
ANDROID_CHANNEL_ID = "general"


class PushNotConfigured(RuntimeError):
    """No service account: the panel says so instead of pretending to send."""


@dataclass
class SendResult:
    ok: bool
    # The token is gone for good (app uninstalled, data cleared): the caller
    # should stop sending to it.
    unregistered: bool = False
    error: Optional[str] = None


def build_message(*, token: Optional[str] = None, topic: Optional[str] = None,
                  title: str, body: str, path: Optional[str]) -> dict:
    """One v1 message.

    Both `notification` and `data`: Firebase shows the `notification` part by
    itself while the app is in the background — the only reliable way on
    phones whose vendors kill background apps — and delivers the `data` part
    to the launcher as intent extras when it is tapped, which is how `path`
    reaches the Trusted Web Activity. While one of the app's own screens is in
    front, PushMessagingService shows it from the same fields.
    """
    if (token is None) == (topic is None):
        raise ValueError("exactly one of token / topic")
    data = {"title": title, "body": body}
    if path:
        data["path"] = path
    message: dict = {
        "notification": {"title": title, "body": body},
        "data": data,
        "android": {
            "priority": "high",
            "notification": {"channel_id": ANDROID_CHANNEL_ID},
        },
    }
    if token is not None:
        message["token"] = token
    else:
        message["topic"] = topic
    return {"message": message}


class FcmSender:
    def __init__(self, service_account_file: str, timeout: int = 15):
        if not service_account_file:
            raise PushNotConfigured(
                "FCM_SERVICE_ACCOUNT_FILE تنظیم نشده؛ ارسال اعلان خاموش است.")
        # Imported here so a deployment without push never needs google-auth
        # just to import the app.
        from google.oauth2 import service_account
        self._credentials = service_account.Credentials.from_service_account_file(
            service_account_file, scopes=[_SCOPE])
        self._project_id = self._credentials.project_id
        self._timeout = timeout

    def _access_token(self) -> str:
        if not self._credentials.valid:
            import google.auth.transport.requests
            self._credentials.refresh(google.auth.transport.requests.Request())
        return self._credentials.token

    def send(self, *, token: Optional[str] = None, topic: Optional[str] = None,
             title: str, body: str, path: Optional[str] = None) -> SendResult:
        payload = json.dumps(build_message(token=token, topic=topic, title=title,
                                           body=body, path=path)).encode("utf-8")
        try:
            request = urllib.request.Request(
                f"https://fcm.googleapis.com/v1/projects/{self._project_id}/messages:send",
                data=payload,
                headers={"Authorization": f"Bearer {self._access_token()}",
                         "Content-Type": "application/json; charset=utf-8"},
                method="POST")
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                response.read()
            return SendResult(ok=True)
        except HTTPError as exc:
            return _from_http_error(exc)
        except (URLError, TimeoutError, OSError) as exc:
            log.warning("fcm: unreachable: %s", exc)
            return SendResult(ok=False, error=f"FCM در دسترس نیست: {exc}")
        except Exception as exc:  # google-auth refresh failures, mostly
            log.exception("fcm: send failed")
            return SendResult(ok=False, error=f"ارسال ناموفق: {exc}")


def _from_http_error(exc: HTTPError) -> SendResult:
    """FCM says a token is dead with UNREGISTERED (404), and with
    INVALID_ARGUMENT (400) when the token string itself is malformed. Either
    way the token will never work again, so both mark it."""
    try:
        detail = json.loads(exc.read().decode("utf-8") or "{}").get("error", {})
    except (ValueError, UnicodeDecodeError):
        detail = {}
    codes = {d.get("errorCode") for d in detail.get("details", []) if isinstance(d, dict)}
    status = detail.get("status")
    unregistered = "UNREGISTERED" in codes or (
        exc.code == 400 and status == "INVALID_ARGUMENT" and "token" in
        str(detail.get("message", "")).lower())
    message = detail.get("message") or f"HTTP {exc.code}"
    return SendResult(ok=False, unregistered=unregistered, error=message)
