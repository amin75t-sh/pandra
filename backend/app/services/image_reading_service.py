#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Orchestrates the vision boundary for the Tutor: bytes off disk, reading back.

Thin on purpose. Every safety gate lives in ai/rag/vision.py, which is unit
tested without a network; this layer only turns a stored attachment into the
base64 that boundary wants, and turns an `unreadable` verdict into a Persian
message the student can act on.
"""
import base64

from ai.rag import vision
from backend.app.services import attachment_store

_UNREADABLE_MSG = ("عکس خوانا نیست — نورش را بهتر کن یا از نزدیک‌تر بگیر و "
                   "دوباره بفرست.")


class ImageUnreadable(Exception):
    """The model looked and honestly reported it could not read the image.
    Distinct from VisionError, which means the reply itself was unusable."""

    def __init__(self, message: str = _UNREADABLE_MSG):
        super().__init__(message)
        self.message = message


class ImageReadingService:
    def read(self, attachment, *, subject: str, user_text: str) -> dict:
        """Read an attachment once. Raises ImageUnreadable, VisionError,
        RateLimitError or URLError — the caller maps each to its own response."""
        b64 = base64.b64encode(attachment_store.read_bytes(attachment.id)).decode()
        reading = vision.read_image(b64, mime=attachment.mime or "image/jpeg",
                                    subject=subject, user_text=user_text)
        if reading["kind"] == "unreadable":
            raise ImageUnreadable()
        return reading

    def revise(self, previous: dict, correction: str, *, subject: str) -> dict:
        """Re-derive a reading from the student's correction. Text only."""
        return vision.revise_reading(previous, correction, subject=subject)

    # ---- Primary V2 (independent prompt/scope; V1 methods above untouched) ----
    def read_primary(self, attachment, scope, user_text: str) -> dict:
        from backend.app.services.primary.vision import PrimaryVisionService
        return PrimaryVisionService().read_primary(attachment, scope, user_text)

    def revise_primary(self, previous: dict, correction: str, scope) -> dict:
        from backend.app.services.primary.vision import PrimaryVisionService
        return PrimaryVisionService().revise_primary(previous, correction, scope)

    def read_neutral(self, user, attachment, *, user_text: str = "") -> dict:
        """Read an attachment once before subject selection (V1 or Primary V2)."""
        from backend.app.services.primary.access import primary_grade_of
        if primary_grade_of(user) is not None:
            from backend.app.services.primary.vision import PrimaryVisionService
            return PrimaryVisionService().read_primary_neutral(
                attachment, user=user, user_text=user_text)
        return self.read(attachment, subject="", user_text=user_text)
