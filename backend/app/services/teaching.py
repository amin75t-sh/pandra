#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Encoding, safe decoding, readable fallback text, and validity helpers for TeachingV1."""
from typing import Any, List, Optional

from pydantic import ValidationError

from backend.app.schemas.teaching import TeachingV1


def encode_teaching(value: TeachingV1) -> dict:
    """Serialize a validated ``TeachingV1`` into a JSON-safe dict for persistence."""
    return value.model_dump()


def decode_teaching(raw: Any) -> Optional[TeachingV1]:
    """Safely parse stored teaching JSON.

    Unknown versions or malformed payloads degrade to ``None`` so history reads
    never 500 when older clients/servers encounter a newer schema.
    """
    if raw is None:
        return None
    if isinstance(raw, TeachingV1):
        return raw
    if not isinstance(raw, dict):
        return None
    if raw.get("version") != 1:
        return None
    try:
        return TeachingV1.model_validate(raw)
    except ValidationError:
        return None


def _card_is_solved(card: Any) -> bool:
    if isinstance(card, dict):
        status = card.get("status")
        final = card.get("final")
        steps = card.get("steps") or []
    else:
        status = getattr(card, "status", None)
        final = getattr(card, "final", None)
        steps = getattr(card, "steps", None) or []
    if status != "solved":
        return False
    if not str(final or "").strip():
        return False
    for step in steps:
        if isinstance(step, dict):
            body = step.get("body")
            indices = step.get("source_indices") or []
        else:
            body = getattr(step, "body", None)
            indices = getattr(step, "source_indices", None) or []
        if str(body or "").strip() and any(isinstance(i, int) and not isinstance(i, bool) and i >= 1 for i in indices):
            return True
    return False


def has_solved_teaching_card(value: Any) -> bool:
    """True iff at least one card is validly solved with cited step + final answer."""
    decoded = decode_teaching(value)
    if decoded is None:
        return False
    return any(_card_is_solved(card) for card in decoded.cards)


def is_partial_teaching(value: Any) -> bool:
    """True iff the response contains both solved and non-solved cards."""
    decoded = decode_teaching(value)
    if decoded is None or not decoded.cards:
        return False
    solved = sum(1 for card in decoded.cards if _card_is_solved(card))
    return 0 < solved < len(decoded.cards)


def fallback_text(value: TeachingV1) -> str:
    """Readable plain-Markdown text for legacy clients, search, and history previews."""
    blocks: List[str] = []
    if value.reading and value.reading.strip():
        blocks.append(f"از روی عکس خواندم:\n{value.reading.strip()}")

    for card in value.cards:
        heading = f"**سؤال {card.number} — {card.title}**" if card.number else f"**{card.title}**"
        lines: List[str] = [heading]
        if card.status == "solved":
            for idx, step in enumerate(card.steps, start=1):
                body = step.body.strip()
                if body:
                    lines.append(f"قدم {idx}: {body}")
            if card.final and card.final.strip():
                lines.append(f"جواب نهایی: {card.final.strip()}")
        else:
            guidance = (card.guidance or "").strip()
            if guidance:
                lines.append(guidance)
            else:
                lines.append("برای این سؤال منبع کافی در کتاب پیدا نشد.")
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks).strip()
