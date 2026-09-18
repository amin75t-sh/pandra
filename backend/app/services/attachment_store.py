#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Filesystem store for Tutor image attachments.

Two jobs, both security-shaped:

1. **Sanitize.** Whatever the client sends is decoded by Pillow and re-encoded as
   a fresh JPEG. That verifies it really is an image (a renamed .exe dies here,
   not at the extension check), drops every EXIF tag including GPS coordinates —
   these are photos minors take at home — and bounds the pixel size.
2. **Sign.** An <img> tag cannot send `Authorization: Bearer`, and the whole app
   authenticates that way. Serving from an unguessable static path would make a
   leaked URL a permanent grant, so the URL carries a short-lived HMAC instead.
"""
import hashlib
import hmac
import io
import os
import secrets
import time
from typing import Dict

from PIL import Image, UnidentifiedImageError
from PIL.Image import DecompressionBombError

from backend.app.config import settings

_URL_PREFIX = "/api/app/tutor/attachments"


class UploadRejected(ValueError):
    """The upload is not something we will store. `.message` is Persian and
    safe to show the student directly."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _secret() -> bytes:
    configured = (settings.ATTACHMENT_URL_SECRET or "").strip()
    if configured:
        return configured.encode()
    # Per-process fallback: signed URLs stop verifying after a restart, so the
    # frontend re-fetches the message and gets fresh ones. Fails closed.
    global _EPHEMERAL_SECRET
    if not _EPHEMERAL_SECRET:
        _EPHEMERAL_SECRET = secrets.token_hex(32)
    return _EPHEMERAL_SECRET.encode()


_EPHEMERAL_SECRET = ""


def _dir() -> str:
    os.makedirs(settings.ATTACHMENT_DIR, exist_ok=True)
    return settings.ATTACHMENT_DIR


def path_for(attachment_id: str) -> str:
    # The id is server-generated via secrets.token_hex(16), never client
    # input, so no traversal defense is needed here.
    return os.path.join(_dir(), f"{attachment_id}.jpg")


def save_upload(user_id: str, raw: bytes) -> Dict:
    """Sanitize, downscale, store. Returns the metadata row fields."""
    if not raw:
        raise UploadRejected("فایلی دریافت نشد.")
    if len(raw) > settings.ATTACHMENT_MAX_BYTES:
        mb = settings.ATTACHMENT_MAX_BYTES // (1024 * 1024)
        raise UploadRejected(f"حجم عکس بیشتر از {mb} مگابایت است.")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError,
            DecompressionBombError) as e:
        raise UploadRejected("فایل ارسالی یک عکس معتبر نیست.") from e

    img = img.convert("RGB")  # also flattens alpha / palette modes
    cap = settings.ATTACHMENT_MAX_EDGE
    if max(img.size) > cap:
        scale = cap / max(img.size)
        img = img.resize((round(img.width * scale), round(img.height * scale)),
                         Image.LANCZOS)

    out = io.BytesIO()
    # No `exif=` argument: the re-encode writes none, which is the point.
    img.save(out, format="JPEG", quality=85, optimize=True)
    data = out.getvalue()

    attachment_id = secrets.token_hex(16)
    with open(path_for(attachment_id), "wb") as f:
        f.write(data)
    return {"id": attachment_id, "mime": "image/jpeg", "bytes": len(data),
            "width": img.width, "height": img.height,
            "sha256": hashlib.sha256(data).hexdigest()}


def read_bytes(attachment_id: str) -> bytes:
    with open(path_for(attachment_id), "rb") as f:
        return f.read()


def delete_file(attachment_id: str) -> None:
    try:
        os.remove(path_for(attachment_id))
    except FileNotFoundError:
        pass


def _sign(attachment_id: str, exp: str) -> str:
    return hmac.new(_secret(), f"{attachment_id}:{exp}".encode(),
                    hashlib.sha256).hexdigest()


def signed_path(attachment_id: str, ttl: int | None = None) -> str:
    exp = str(int(time.time()) + (ttl or settings.ATTACHMENT_URL_TTL_SECONDS))
    return f"{_URL_PREFIX}/{attachment_id}?exp={exp}&sig={_sign(attachment_id, exp)}"


def verify(attachment_id: str, exp: str, sig: str) -> bool:
    try:
        if int(exp) < int(time.time()):
            return False
    except (TypeError, ValueError):
        return False
    try:
        return hmac.compare_digest(_sign(attachment_id, exp), sig or "")
    except TypeError:
        return False
