#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Devices in, pushes out.

Binding a phone to a learner is the part with a real design behind it, and it
is spelled out in claims.py: the app registers anonymously, the logged-in web
app presents the app's signed claim, and only then does the install carry a
`user_id`. Everything that targets "this learner" goes through that column.
"""
import hmac
import logging
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.errors import APIError, bad_request, forbidden
from backend.app.models.auth import User
from backend.app.models.push import Device, PushMessage
from backend.app.services.push import claims
from backend.app.services.push.fcm import FcmSender, SendResult

log = logging.getLogger("push")

TOPIC_ALL = "all"   # every install subscribes (push/Push.kt)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PushService:
    def __init__(self, db: Session):
        self.db = db

    # ---- devices -----------------------------------------------------------
    def register(self, *, install_id: str, secret: str, fcm_token: str,
                 platform: str, app_version: Optional[str]) -> Device:
        """Create or refresh an install.

        The first registration fixes the secret. A later one with a different
        secret is refused rather than overwritten: otherwise anyone who learned
        an install id could re-point that phone's pushes at a token of their
        own, or re-key it and forge its claims.
        """
        device = self.db.query(Device).filter_by(install_id=install_id).one_or_none()
        if device is None:
            device = Device(install_id=install_id, secret=secret)
            self.db.add(device)
        elif not hmac.compare_digest(device.secret, secret):
            raise forbidden("DEVICE_SECRET_MISMATCH", "این دستگاه با کلید دیگری ثبت شده است.")
        # One token, one install. Firebase can hand a token back to a reinstall
        # before the old row has been told it is dead; left alone, a learner's
        # push would reach whoever holds the older row's user_id.
        (self.db.query(Device)
         .filter(Device.fcm_token == fcm_token, Device.install_id != install_id)
         .update({Device.fcm_token: None}, synchronize_session=False))
        device.fcm_token = fcm_token
        device.platform = platform
        device.app_version = app_version
        device.last_seen_at = _now()
        self.db.commit()
        return device

    def claim(self, user: User, raw_claim: str, *, now: Optional[int] = None) -> Device:
        """Bind the install behind `raw_claim` to `user`.

        Last claim wins: a shared phone follows whoever logged in on it most
        recently, which is who is holding it. The previous learner stops
        receiving that phone's pushes, which is the point.
        """
        parsed = claims.parse(raw_claim)
        if parsed is None:
            raise bad_request("کد دستگاه نامعتبر است.", {"field": "claim"})
        device = self.db.query(Device).filter_by(install_id=parsed.install_id).one_or_none()
        if device is None:
            # The app's registration has not landed yet (first launch, and the
            # web app signed in faster). 404 tells the web app to try again,
            # not to give up the claim.
            raise APIError(404, "DEVICE_NOT_REGISTERED", "این دستگاه هنوز ثبت نشده است.")
        now = int(time.time()) if now is None else now
        if not claims.is_valid(parsed, device.secret, now, settings.DEVICE_CLAIM_MAX_AGE_SECONDS):
            raise forbidden("DEVICE_CLAIM_INVALID", "کد دستگاه معتبر نیست یا منقضی شده است.")
        if device.user_id != user.id:
            device.user_id = user.id
            device.linked_at = _now()
        self.db.commit()
        return device

    def unlink(self, user: User, install_id: str) -> None:
        """Logout. Only the learner the device is bound to can release it."""
        device = self.db.query(Device).filter_by(install_id=install_id).one_or_none()
        if device is not None and device.user_id == user.id:
            device.user_id = None
            device.linked_at = None
            self.db.commit()

    # ---- sending -----------------------------------------------------------
    def deliver(self, message: PushMessage,
                sender_factory: Callable[[], FcmSender]) -> PushMessage:
        """Send `message` and write the outcome onto it. Never raises for a
        delivery problem: the row is the report, and the panel shows it."""
        try:
            sender = sender_factory()
        except Exception as exc:
            message.status = "failed"
            message.error = str(exc)
            return message

        if message.target == "all":
            result = sender.send(topic=TOPIC_ALL, title=message.title,
                                 body=message.body, path=message.path)
            message.status = "sent" if result.ok else "failed"
            message.error = result.error
            return message

        devices = self._devices_for_phone(message.target_phone or "")
        if not devices:
            message.status = "failed"
            message.sent_count = message.failed_count = 0
            message.error = "هیچ گوشی‌ای به این شماره وصل نیست."
            return message

        sent = failed = 0
        errors: list[str] = []
        for device in devices:
            result: SendResult = sender.send(token=device.fcm_token, title=message.title,
                                             body=message.body, path=message.path)
            if result.ok:
                sent += 1
                continue
            failed += 1
            if result.error:
                errors.append(result.error)
            if result.unregistered:
                device.fcm_token = None
        message.sent_count, message.failed_count = sent, failed
        message.status = "sent" if sent else "failed"
        message.error = "؛ ".join(dict.fromkeys(errors)) or None
        return message

    def send_to_user(self, user_id: str, *, title: str, body: str,
                     path: Optional[str] = None) -> tuple[int, int]:
        """Push one message to every live install bound to this learner.

        Returns `(sent, failed)`. Unlike `deliver` there is no PushMessage row:
        this is not a panel broadcast with a report to show, it is the tail of
        a notification the learner already has in their list. Dead tokens
        Firebase reports as unregistered are cleared here, as `deliver` does.
        Never raises: a push is a nudge, and losing it must not fail the job
        that earned it."""
        devices = (self.db.query(Device)
                   .filter(Device.user_id == user_id, Device.fcm_token.isnot(None))
                   .all())
        if not devices:
            return 0, 0
        try:
            sender = default_sender()
        except Exception as exc:  # PushNotConfigured when no service account is set
            log.warning("push: notification push skipped, FCM not configured: %s", exc)
            return 0, 0
        sent = failed = 0
        for device in devices:
            result: SendResult = sender.send(token=device.fcm_token, title=title,
                                             body=body, path=path)
            if result.ok:
                sent += 1
                continue
            failed += 1
            if result.unregistered:
                device.fcm_token = None
        self.db.commit()
        return sent, failed

    def _devices_for_phone(self, phone: str) -> list[Device]:
        user = self.db.query(User).filter_by(phone=phone).one_or_none()
        if user is None:
            return []
        return (self.db.query(Device)
                .filter(Device.user_id == user.id, Device.fcm_token.isnot(None))
                .all())


def default_sender() -> FcmSender:
    return FcmSender(settings.FCM_SERVICE_ACCOUNT_FILE, settings.FCM_TIMEOUT_SECONDS)
