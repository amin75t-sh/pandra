#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The device claim: how a logged-in web app proves which phone it is on.

The Android app holds the push token but no session; the web app, running
inside it as a Trusted Web Activity, holds the session but cannot see the
token. So on every launch the app mints a claim, signed with the secret it
registered, and puts it on the web app's start URL:

    v1.<install id>.<issued at, unix seconds>.<hex HMAC-SHA256>

The web app presents it here along with its bearer token, and the device is
bound to that learner. Signing is what stops a claim being forged from an
install id alone; the age limit is what makes an old one found in a browser
history worthless.

This is the backend's copy of `push/DeviceClaim.kt`. The two must agree byte
for byte — `test_push_claims.py` and `DeviceClaimTest.kt` assert the same
vector for exactly that reason.
"""
import hashlib
import hmac
from dataclasses import dataclass
from typing import Optional

VERSION = "v1"


@dataclass(frozen=True)
class Claim:
    install_id: str
    issued_at: int
    signature: str

    @property
    def body(self) -> str:
        return f"{VERSION}.{self.install_id}.{self.issued_at}"


def sign(secret: str, install_id: str, issued_at: int) -> str:
    body = f"{VERSION}.{install_id}.{issued_at}"
    digest = hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256)
    return f"{body}.{digest.hexdigest()}"


def parse(raw: str) -> Optional[Claim]:
    """Shape only — says nothing about whether the signature is good."""
    if not raw or len(raw) > 256:
        return None
    parts = raw.split(".")
    if len(parts) != 4 or parts[0] != VERSION:
        return None
    _, install_id, issued_at, signature = parts
    if not install_id or not issued_at.isdigit() or len(signature) != 64:
        return None
    return Claim(install_id=install_id, issued_at=int(issued_at), signature=signature)


def is_valid(claim: Claim, secret: str, now: int, max_age: int) -> bool:
    """Signature and age.

    The window is symmetric on purpose: `issued_at` is the *phone's* clock,
    and a phone set a day ahead is common enough that refusing any claim from
    "the future" would leave its owner unable to receive a single targeted
    push. The age limit is about stale claims in a history, not precision.
    """
    if abs(now - claim.issued_at) > max_age:
        return False
    expected = sign(secret, claim.install_id, claim.issued_at).rsplit(".", 1)[1]
    return hmac.compare_digest(expected, claim.signature)
