#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Model classifier for a reply to a pending image-reading card.

The deterministic patterns in tutor_service cover obvious confirmations
(«آره»، «حل کن») and obvious corrections («اشتباه»، «نیست»). For anything
else the model decides: it sees the pending reading and the learner's reply.

Returns "confirm" | "correct", or None when the model cannot decide (the caller
keeps its deterministic result as fallback).
"""
import json
import logging
import re

from ai.rag.clients import chat

log = logging.getLogger("reading.reply")

SYSTEM = """\
تو دستیار تشخیص پاسخ دانش‌آموز به کارت «خوانش تصویر» یک معلم خصوصی هستی.
معلم از تصویر دانش‌آموز خوانشی استخراج کرده و پرسیده: «درست است؟ اگر جایی اشتباه است، همین‌جا بنویس.»
پیام دانش‌آموز را به یکی از این دو دسته بده:
- confirm: خوانش را تأیید می‌کند، یا می‌گوید درست است / برو جلو / اوکیه / حله، یا می‌خواهد معلم همان را حل یا توضیح دهد یا ادامه دهد.
- correct: خوانش یا متن تصویر را اصلاح یا تکمیل می‌کند؛ مثلاً می‌گوید اشتباه است، عدد یا کلمه‌ای را عوض می‌کند، یا متن درست را می‌نویسد.
اگر پیام هم تأیید است و هم درخواست ادامه، confirm است. اگر مطمئن نیستی، action را خالی بگذار.
خروجی فقط یک JSON است:
{"action":"confirm|correct","reason":"..."}
"""


def _extract_json(text: str):
    s = (text or "").strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s).strip()
    match = re.search(r"\{.*\}", s, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:  # noqa: BLE001
        return None


def _reading_summary(reading) -> dict:
    reading = reading or {}
    questions = []
    for q in (reading.get("questions") or [])[:10]:
        if not isinstance(q, dict):
            continue
        questions.append({
            "num": str(q.get("num") or ""),
            "summary": str(q.get("summary") or "")[:120],
            "topic": str(q.get("topic") or "")[:120],
        })
    return {
        "kind": reading.get("kind"),
        "reading": str(reading.get("reading") or "")[:600],
        "subject": reading.get("subject"),
        "topics": [str(t) for t in (reading.get("topics") or [])[:6]],
        "questions": questions,
        "verbatim": [str(v) for v in (reading.get("verbatim") or [])[:10]],
    }


def classify(text: str, reading, *, chat_fn=None):
    """Return "confirm" | "correct", or None if the model cannot decide."""
    text = (text or "").strip()
    if not text:
        return None
    payload = {"reading": _reading_summary(reading), "reply": text}
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    fn = chat_fn or chat
    for attempt in range(2):
        try:
            raw = fn(messages, max_tokens=150, temperature=0.0)
            data = _extract_json(raw)
            action = str((data or {}).get("action") or "").strip()
            if action in ("confirm", "correct"):
                return action
        except Exception as e:  # noqa: BLE001 -- caller falls back to rules
            log.warning("reading reply classifier attempt %d failed: %s: %s",
                        attempt + 1, type(e).__name__, e)
    return None
