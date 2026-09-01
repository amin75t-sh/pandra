#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Conversation titles for the Tutor history list.

Two stages, so the list never shows an untitled chat and no request waits on a
model call: `fallback_title` runs inline with the first user message, then
`generate_title` runs as a BackgroundTask and overwrites it with a short
readable title. If the provider is down the fallback simply stands.
"""
import logging

from backend.app.database import SessionLocal
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.llm_client import llm_client

log = logging.getLogger("tutor.title")

MAX_TITLE_CHARS = 40

_SYSTEM = (
    "تو عنوان‌ساز یک گفتگوی آموزشی هستی. برای سؤال دانش‌آموز یک عنوان کوتاه "
    "فارسی بین ۳ تا ۶ کلمه بنویس. فقط خود عنوان را بنویس: بدون نقل‌قول، بدون "
    "نقطه در پایان، بدون توضیح اضافه."
)


def fallback_title(text: str) -> str:
    """The first words of the student's question, collapsed and truncated on a
    word boundary. Deterministic and free — it is what the student sees until
    (and if) the model call lands."""
    clean = " ".join((text or "").split())
    if len(clean) <= MAX_TITLE_CHARS:
        return clean
    cut = clean[:MAX_TITLE_CHARS]
    space = cut.rfind(" ")
    if space > MAX_TITLE_CHARS // 3:
        cut = cut[:space]
    return cut.rstrip() + "…"


def generate_title(session_id: str, question: str) -> None:
    """Background task: replace a chat's fallback title with an LLM-written one.

    Opens its own DB session (the request's is closed by the time this runs) and
    swallows every failure — a title is a nicety, never a reason to surface an
    error to a student who already got their answer.
    """
    try:
        raw = llm_client.complete(
            [{"role": "system", "content": _SYSTEM},
             {"role": "user", "content": question}],
            max_tokens=32)
        title = " ".join((raw or "").split()).strip(" \"'«».:-")[:MAX_TITLE_CHARS]
    except Exception:  # noqa: BLE001 — provider/transport/parse, all non-fatal
        log.warning("title generation failed for session %s", session_id,
                    exc_info=True)
        return
    if not title:
        return
    db = SessionLocal()
    try:
        TutorRepository(db).set_title(session_id, title)
    finally:
        db.close()
