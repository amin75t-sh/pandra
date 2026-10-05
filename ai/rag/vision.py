#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vision reading boundary: an image in, a validated structured reading out.

This module is the ONLY place that sends an image to the chat gateway. It is
deliberately paranoid, because every failure mode here looks like success:
a truncated reply still parses, and a fabricated reading still reads fluently.
See docs/superpowers/specs/2026-09-18-tutor-image-analysis-design.md.

No DB, no FastAPI — pure AI boundary, so the whole safety contract is unit
testable with no network.
"""
import base64
import json
import os
import re
from typing import Any, Dict

from ai.common.logging import get_logger
from ai.config.prompts import render_prompt
from ai.rag.clients import CHAT_API_KEY, CHAT_URL, _post

log = get_logger("ai.rag.vision")

KINDS = frozenset({"chart", "problem", "textbook_page", "other", "unreadable"})

# Pinned SEPARATELY from MODEL_NAME on purpose: a route that answers text well
# may drop the image entirely and fabricate a fluent reading with
# finish_reason="stop". Changing the chat model must never silently change the
# vision route. Task 1's probe decides this value.
VISION_MODEL = os.environ.get("VISION_MODEL", "ag/gemini-3.6-flash-high")
VISION_MAX_TOKENS = int(os.environ.get("VISION_MAX_TOKENS", "1500"))
VISION_TIMEOUT_S = int(os.environ.get("VISION_TIMEOUT_S", "180"))

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")
_REQUIRED = ("kind", "reading", "subject", "data", "verbatim", "query", "unclear")


class VisionError(RuntimeError):
    """The gateway returned something we refuse to consume: a truncated reply,
    unparseable JSON, an unknown kind, or a readable kind with no verbatim
    evidence. Callers surface a Persian retry message."""


def _post_chat(payload: dict) -> dict:
    """Seam for tests. The only network call in this module."""
    headers = {}
    if CHAT_API_KEY:
        headers["Authorization"] = f"Bearer {CHAT_API_KEY}"
    return _post(CHAT_URL, payload, headers=headers, timeout=VISION_TIMEOUT_S)


def _payload(messages: list) -> dict:
    return {"model": VISION_MODEL, "messages": messages,
            "max_tokens": VISION_MAX_TOKENS, "temperature": 0.0,
            "reasoning_effort": "none"}


def _extract(resp: dict) -> str:
    """Return the content string, or raise if the reply was not a clean stop.

    A non-"stop" finish means the model was cut off mid-JSON. The ocr_* tools
    learned this the expensive way: partial pages were spliced into the corpus
    because nobody checked.
    """
    choice = (resp.get("choices") or [{}])[0]
    finish = choice.get("finish_reason")
    if finish != "stop":
        raise VisionError(f"vision reply finish_reason={finish!r}, refusing to use it")
    return (choice.get("message") or {}).get("content") or ""


def _parse(content: str) -> Dict[str, Any]:
    body = _FENCE.sub("", content.strip())
    try:
        data = json.loads(body)
    except (ValueError, TypeError) as e:
        raise VisionError(f"vision reply is not JSON: {e}") from e
    if not isinstance(data, dict):
        raise VisionError("vision reply is not a JSON object")
    return data


def _validate(data: Dict[str, Any]) -> Dict[str, Any]:
    kind = data.get("kind")
    if kind not in KINDS:
        raise VisionError(f"unknown kind {kind!r}")
    out = {
        "kind": kind,
        "reading": str(data.get("reading") or "").strip(),
        "subject": str(data.get("subject") or "").strip(),
        "data": data.get("data") if isinstance(data.get("data"), dict) else {},
        "verbatim": [str(v) for v in (data.get("verbatim") or []) if str(v).strip()],
        "query": str(data.get("query") or "").strip(),
        "unclear": [str(u) for u in (data.get("unclear") or []) if str(u).strip()],
    }
    # An image with nothing to quote has nothing to extract. Requiring verbatim
    # is what makes a fabricated reading visible to the student in the card.
    if out["kind"] != "unreadable" and not out["verbatim"]:
        raise VisionError(f"kind={out['kind']} with empty verbatim")
    if out["kind"] != "unreadable" and not out["reading"]:
        raise VisionError(f"kind={out['kind']} with empty reading")
    assert set(out) == set(_REQUIRED)
    return out


def _attempt(messages: list) -> Dict[str, Any]:
    return _validate(_parse(_extract(_post_chat(_payload(messages)))))


def _with_one_retry(messages: list, what: str) -> Dict[str, Any]:
    """One retry, then give up. Transient truncation and the odd malformed reply
    recover on a second pass; a route that does not forward images never will,
    so retrying harder only burns the student's time."""
    try:
        return _attempt(messages)
    except VisionError as first:
        log.warning("%s: first attempt rejected (%s); retrying once", what, first)
        try:
            return _attempt(messages)
        except VisionError as second:
            log.error("%s: retry rejected too (%s)", what, second)
            raise


def read_image(image_b64: str, *, mime: str = "image/jpeg", subject: str = "",
               user_text: str = "") -> Dict[str, Any]:
    """Read one image into a validated reading. Runs exactly once per image in
    the product flow — corrections go through `revise_reading` instead.

    Raises VisionError on a reply we refuse to consume, RateLimitError on 429,
    URLError when the gateway is unreachable.
    """
    system = render_prompt("image_reader.system", subject=subject or "نامشخص",
                           user_text=user_text or "(بدون متن)")
    messages = [{"role": "user", "content": [
        {"type": "text", "text": system},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
    ]}]
    return _with_one_retry(messages, "read_image")


def revise_reading(previous: Dict[str, Any], correction: str, *,
                   subject: str = "") -> Dict[str, Any]:
    """Re-derive a reading from the student's correction. TEXT ONLY — the image
    is not resent.

    This rebuilds `query` as well as `reading`. Leaving `query` stale is the bug
    that would make the whole confirmation gate decorative: a student who
    corrects «فنر» to «آونگ» would still get springs retrieved, and the answer
    would be fluent, sourced, and wrong.
    """
    system = render_prompt(
        "image_reader.revise_system",
        previous=json.dumps(previous, ensure_ascii=False),
        correction=correction.strip(), subject=subject or "نامشخص")
    return _with_one_retry([{"role": "user", "content": system}], "revise_reading")


def read_page_json(image_png: bytes, prompt: str, *, max_tokens: int = 6000) -> Dict[str, Any]:
    """One page image in, one JSON object out — for OFFLINE ingest (the final
    exam bank), not the tutor flow. Same paranoia as `read_image`: a cut-off
    reply or non-JSON is refused, with exactly one retry. Shape validation is
    the caller's job (ai/ingest/final_exam_extract.py)."""
    b64 = base64.b64encode(image_png).decode("ascii")
    messages = [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
    ]}]
    payload = _payload(messages)
    payload["max_tokens"] = max_tokens

    def attempt() -> Dict[str, Any]:
        return _parse(_extract(_post_chat(payload)))

    try:
        return attempt()
    except VisionError as first:
        log.warning("read_page_json: first attempt rejected (%s); retrying once", first)
        return attempt()
