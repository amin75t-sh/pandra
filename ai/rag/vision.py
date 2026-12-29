#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vision reading boundary: an image in, a validated structured reading out.

This module is the ONLY place a learner's image reaches the chat gateway (the
book OCR tools use clients.ocr_image). It is deliberately paranoid, because
every failure mode here looks like success: a truncated reply still parses, and
a fabricated reading still reads fluently.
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
from ai.rag.clients import MODEL_NAME, post_chat

log = get_logger("ai.rag.vision")

KINDS = frozenset({"chart", "problem", "textbook_page", "other", "unreadable"})

# Pinned SEPARATELY from MODEL_NAME on purpose: a route that answers text well
# may drop the image entirely and fabricate a fluent reading with
# finish_reason="stop". Changing the chat model must never silently change the
# vision route. Task 1's probe decides this value.
# 2026-10-27: everything Pandra does for a learner (chat, roadmap, details,
# photos in chat) runs on ONE model, the product's chat model. arv/GPT-4.1-Mini
# answered 404 and the cx/* pool shares a ChatGPT account that rejects
# gpt-6-sol. Override with VISION_MODEL only for a deliberate experiment.
VISION_MODEL = os.environ.get("VISION_MODEL") or MODEL_NAME
# Second route for a student's photo. Empty (the default) disables it: the
# product uses a single model. When set to the same model it is skipped too.
VISION_FALLBACK_MODEL = os.environ.get("VISION_FALLBACK_MODEL", "")
# Final exam ingest reads pages with its own model. The tutor route above is
# pinned separately, so changing the ingest model must never move the tutor.
INGEST_VISION_MODEL = os.environ.get("FINAL_EXAM_VISION_MODEL", "cx/gpt-6-sol")
INGEST_PAGE_ATTEMPTS = 3
VISION_MAX_TOKENS = int(os.environ.get("VISION_MAX_TOKENS", "2200"))
VISION_TIMEOUT_S = int(os.environ.get("VISION_TIMEOUT_S", "180"))

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")
_REQUIRED = ("kind", "reading", "subject", "data", "verbatim", "query", "unclear")
_OPTIONAL = ("topics", "questions", "grade_hint")


class VisionError(RuntimeError):
    """The gateway returned something we refuse to consume: a truncated reply,
    unparseable JSON, an unknown kind, or a readable kind with no verbatim
    evidence. Callers surface a Persian retry message."""


def _post_chat(payload: dict) -> dict:
    """Seam for tests. The only network call in this module."""
    return post_chat(payload, timeout=VISION_TIMEOUT_S)


def _payload(messages: list, model: str = "") -> dict:
    return {"model": model or VISION_MODEL, "messages": messages,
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


_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_GRADE_WORDS = {
    "10": "10", "دهم": "10", "پایه دهم": "10", "کلاس دهم": "10",
    "11": "11", "یازدهم": "11", "پایه یازدهم": "11", "کلاس یازدهم": "11",
    "12": "12", "دوازدهم": "12", "پایه دوازدهم": "12", "کلاس دوازدهم": "12",
    "other": "other",
    "ابتدایی": "other", "متوسطه اول": "other",
    "سوم": "other", "چهارم": "other", "پنجم": "other", "ششم": "other",
    "هفتم": "other", "هشتم": "other", "نهم": "other",
}


def _grade_hint(raw) -> str:
    """Fold the model's grade_hint onto "10"/"11"/"12"/"other"/""."""
    if raw is None:
        return ""
    text = " ".join(str(raw).translate(_FA_DIGITS).replace("ٔ", "").split())
    if not text:
        return ""
    folded = " ".join(text.replace("\u200c", " ").split())
    if folded in _GRADE_WORDS:
        return _GRADE_WORDS[folded]
    # Tolerate a label plus extra words, e.g. "پایه دهم (علوم تجربی)".
    for key in sorted(_GRADE_WORDS, key=len, reverse=True):
        if key and (folded.startswith(key + " ") or folded.endswith(" " + key)):
            return _GRADE_WORDS[key]
    return ""


def _norm_topics(raw) -> list:
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for item in raw:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out[:6]


def _norm_questions(raw) -> list:
    if not isinstance(raw, (list, tuple)):
        return []
    new_keys = ("id", "number", "text", "subject", "unclear")
    is_new_format = any(
        isinstance(item, dict) and any(k in item for k in new_keys)
        for item in raw
    )
    cap = 60 if is_new_format else 15
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        if is_new_format:
            num = str(item.get("number") or item.get("num") or "").strip()
            text = str(item.get("text") or item.get("summary") or "").strip()
            subject = str(item.get("subject") or "").strip()
            topic = str(item.get("topic") or "").strip()
            qid = str(item.get("id") or "").strip()
            unclear = bool(item.get("unclear", False))
            if not (num or text or topic or subject):
                continue
            q = {
                "num": num,
                "number": num,
                "summary": str(item.get("summary") or text).strip(),
                "topic": topic,
                "text": text,
                "subject": subject,
                "unclear": unclear,
            }
            if qid:
                q["id"] = qid
            out.append(q)
        else:
            q = {key: str(item.get(key) or "").strip()
                 for key in ("num", "summary", "topic")}
            if any(q.values()):
                out.append(q)
        if len(out) == cap:
            break
    return out


def _validate(data: Dict[str, Any]) -> Dict[str, Any]:
    kind = data.get("kind")
    if kind not in KINDS:
        raise VisionError(f"unknown kind {kind!r}")
    out = {
        "kind": kind,
        "reading": str(data.get("reading") or "").strip(),
        "subject": str(data.get("subject") or "").strip(),
        "grade_hint": _grade_hint(data.get("grade_hint")),
        "topics": _norm_topics(data.get("topics")),
        "questions": _norm_questions(data.get("questions")),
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
    assert set(out) == set(_REQUIRED) | set(_OPTIONAL)
    return out


def _attempt(messages: list, model: str = "") -> Dict[str, Any]:
    return _validate(_parse(_latex_safe_json(_extract(_post_chat(_payload(messages, model))))))


def _with_one_retry(messages: list, what: str) -> Dict[str, Any]:
    """One retry, then the fallback model once, then give up. Transient
    truncation and the odd malformed reply recover on a second pass; a route
    that does not forward images never will, so retrying harder only burns the
    student's time. A gateway error (the route is down or locked) skips the
    retry and goes straight to VISION_FALLBACK_MODEL."""
    fallback = VISION_FALLBACK_MODEL if VISION_FALLBACK_MODEL != VISION_MODEL else ""
    try:
        try:
            return _attempt(messages)
        except VisionError as first:
            log.warning("%s: first attempt rejected (%s); retrying once", what, first)
            return _attempt(messages)
    except Exception as e:  # noqa: BLE001 - VisionError or a gateway error
        if not fallback:
            log.error("%s: rejected (%s), no fallback model", what, e)
            raise
        log.warning("%s: %s failed (%s: %s); trying %s", what, VISION_MODEL,
                    type(e).__name__, e, fallback)
        try:
            return _attempt(messages, fallback)
        except Exception as second:  # noqa: BLE001
            log.error("%s: fallback %s failed too (%s)", what, fallback, second)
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


DESCRIBE_MAX_TOKENS = 400


def describe_figure(image_b64: str, *, mime: str = "image/png",
                    prompt: str) -> Dict[str, Any]:
    """Describe one textbook page crop for a tutor figure caption.

    Unlike `read_image` this has no structured reading to validate; the only
    contract is a non-empty description key, and an empty description is a
    legitimate answer meaning "nothing legible here". A truncated reply is
    still rejected — a half sentence would be shown to a student as-is.
    """
    messages = [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
    ]}]
    last: Exception | None = None
    for _ in range(2):
        try:
            resp = _post_chat({**_payload(messages), "max_tokens": DESCRIBE_MAX_TOKENS})
            data = _parse(_extract(resp))
            if "description" not in data:
                raise VisionError("description missing from figure reply")
            desc = " ".join(str(data.get("description") or "").split())[:400].strip()
            labels = [str(x).strip() for x in (data.get("labels") or []) if str(x).strip()]
            return {"description": desc, "labels": labels}
        except VisionError as e:
            last = e
    raise last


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


_JSON_ESCAPE_LETTERS = "ntrbf"
_HEX = "0123456789abcdefABCDEF"


def _latex_safe_json(text: str) -> str:
    r"""Repair single-backslash LaTeX inside a JSON reply, before json.loads.

    The vision model writes `$4 \times 10$` with ONE backslash. Strict JSON
    then either fails (`\m`, `\%`, `\alpha`: invalid escape) or, worse,
    silently corrupts (`\times` -> TAB + "imes", `\frac` -> FF + "rac").

    Scan left to right; at each backslash look at the next character:
      - `\\`, `\"`, `\/`, or `\u` + 4 hex digits: keep (valid, already escaped).
      - one of n t r b f followed by an ASCII letter: a LaTeX command
        (`\times`, `\frac`, `\nu`...), so double the backslash.
      - one of n t r b f followed by anything else: a real JSON escape, keep.
      - any other character: invalid JSON, so it must be LaTeX; double it.

    Known, accepted ambiguity: a genuine newline escape directly followed by an
    ASCII letter (`"\nA)"`) becomes a literal `\nA)`. Rare in Persian text and
    caught by staff review. Backslashes the model already doubled are never
    touched, so a correctly escaped reply passes through unchanged.
    """
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        nxt = text[i + 1] if i + 1 < n else ""
        if nxt in ("\\", '"', "/"):
            out.append(c + nxt)
            i += 2
        elif nxt == "u" and len(text[i + 2:i + 6]) == 4 and all(h in _HEX for h in text[i + 2:i + 6]):
            out.append(text[i:i + 6])
            i += 6
        elif nxt and nxt in _JSON_ESCAPE_LETTERS:
            after = text[i + 2] if i + 2 < n else ""
            if after.isascii() and after.isalpha():
                out.append("\\\\")  # LaTeX command: \times
                i += 1
            else:
                out.append(c + nxt)
                i += 2
        else:
            out.append("\\\\")  # invalid JSON escape: LaTeX
            i += 1
    return "".join(out)


def read_page_json(image_png: bytes, prompt: str, *, max_tokens: int = 6000,
                   text_layer: str = "") -> Dict[str, Any]:
    """One page image in, one JSON object out — for OFFLINE ingest (the final
    exam bank), not the tutor flow. Same paranoia as `read_image`: a cut-off
    reply or non-JSON is refused, retried up to INGEST_PAGE_ATTEMPTS times in all
    (the gateway sometimes streams an empty body, and a refused page drops every
    question on it). Shape validation is
    the caller's job (ai/ingest/final_exam_extract.py). `text_layer`, when
    given, is the PDF's embedded text, sent after the image between the
    TEXT_LAYER delimiters the prompt refers to."""
    b64 = base64.b64encode(image_png).decode("ascii")
    content = [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
    ]
    if text_layer:
        content.append({"type": "text", "text": f"<<<TEXT_LAYER\n{text_layer}\nTEXT_LAYER>>>"})
    messages = [{"role": "user", "content": content}]
    payload = _payload(messages)
    payload["model"] = INGEST_VISION_MODEL
    payload["max_tokens"] = max_tokens

    def attempt() -> Dict[str, Any]:
        return _parse(_latex_safe_json(_extract(_post_chat(payload))))

    for n in range(1, INGEST_PAGE_ATTEMPTS + 1):
        try:
            return attempt()
        except VisionError as exc:
            if n == INGEST_PAGE_ATTEMPTS:
                raise
            log.warning("read_page_json: attempt %d/%d rejected (%s); retrying",
                        n, INGEST_PAGE_ATTEMPTS, exc)
