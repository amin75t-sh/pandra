#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Filesystem store for Tutor voice recordings.

Mirrors `attachment_store.py`:
1. Validates real audio container magic bytes (WebM/Opus, Ogg/Opus, MP4/M4A,
   WAV) and a tight size cap so arbitrary binaries cannot be stored.
2. Serves playback via short-lived HMAC-signed URLs because `<audio>` cannot
   carry `Authorization: Bearer` headers.
"""
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Dict, List, Optional, Tuple

from backend.app.config import settings
from backend.app.services import attachment_store

_URL_PREFIX = "/api/app/tutor/voices"
_MAX_WAVEFORM_BARS = 64


class VoiceRejected(ValueError):
    """The audio upload is invalid. `.message` is Persian and safe to show."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _dir() -> str:
    path = os.path.join(settings.ATTACHMENT_DIR, "voices")
    os.makedirs(path, exist_ok=True)
    return path


def path_for(voice_id: str, ext: str) -> str:
    # Both `voice_id` (server-generated hex) and `ext` (allowlisted) are safe.
    return os.path.join(_dir(), f"{voice_id}.{ext}")


def _detect_audio_format(raw: bytes) -> Optional[Tuple[str, str]]:
    """Inspect magic bytes and return `(mime, ext)` for supported audio containers."""
    if len(raw) < 12:
        return None
    if raw[:4] == b"\x1a\x45\xdf\xa3":
        return ("audio/webm", "webm")
    if raw[:4] == b"OggS":
        return ("audio/ogg", "ogg")
    if raw[4:8] == b"ftyp":
        return ("audio/mp4", "m4a")
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        return ("audio/wav", "wav")
    return None


def parse_waveform(raw_waveform: Optional[str]) -> List[int]:
    """Parse an optional JSON array of 0..100 bar heights; bad input -> []."""
    if not raw_waveform:
        return []
    try:
        parsed = json.loads(raw_waveform)
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    out: List[int] = []
    for item in parsed[:_MAX_WAVEFORM_BARS]:
        if isinstance(item, (int, float)):
            out.append(max(0, min(100, int(round(item)))))
    return out


def save_upload(user_id: str, raw: bytes, *, duration_ms: int = 0,
                waveform: Optional[List[int]] = None) -> Dict:
    """Validate and store one compressed audio clip. Returns model row fields."""
    if not raw:
        raise VoiceRejected("فایل صوتی دریافت نشد.")
    if len(raw) > settings.VOICE_MAX_BYTES:
        mb = max(1, settings.VOICE_MAX_BYTES // (1024 * 1024))
        raise VoiceRejected(f"حجم فایل صوتی بیشتر از {mb} مگابایت است.")
    detected = _detect_audio_format(raw)
    if detected is None:
        raise VoiceRejected("فرمت فایل صوتی پشتیبانی نمی‌شود.")
    mime, ext = detected

    safe_duration = max(0, min(int(duration_ms or 0), settings.VOICE_MAX_DURATION_MS))
    safe_waveform = [max(0, min(100, int(v))) for v in (waveform or [])[:_MAX_WAVEFORM_BARS]]

    voice_id = secrets.token_hex(16)
    with open(path_for(voice_id, ext), "wb") as f:
        f.write(raw)
    return {
        "id": voice_id,
        "mime": mime,
        "ext": ext,
        "bytes": len(raw),
        "duration_ms": safe_duration,
        "waveform": safe_waveform,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def delete_file(voice_id: str, ext: str) -> None:
    try:
        os.remove(path_for(voice_id, ext))
    except FileNotFoundError:
        pass


def _sign(voice_id: str, exp: str) -> str:
    return hmac.new(attachment_store._secret(), f"voice:{voice_id}:{exp}".encode(),
                    hashlib.sha256).hexdigest()


def signed_path(voice_id: str, ttl: int | None = None) -> str:
    exp = str(int(time.time()) + (ttl or settings.VOICE_URL_TTL_SECONDS))
    return f"{_URL_PREFIX}/{voice_id}?exp={exp}&sig={_sign(voice_id, exp)}"


def verify(voice_id: str, exp: str | None, sig: str | None) -> bool:
    if not voice_id or not exp or not sig:
        return False
    try:
        if int(exp) < int(time.time()):
            return False
    except ValueError:
        return False
    expected = _sign(voice_id, exp)
    return hmac.compare_digest(expected, sig)
