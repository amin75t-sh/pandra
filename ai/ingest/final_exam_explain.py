#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One grounded step-by-step explanation per question, written once at ingest
time and reviewed by staff — never generated per learner."""
from typing import Callable, Optional

from ai.config.prompts import get_prompt


def write_explanation(q, chunks: list[dict], chat_fn: Optional[Callable] = None) -> Optional[str]:
    if chat_fn is None:
        from functools import partial
        from ai.rag.clients import OFFLINE_MODEL, chat
        chat_fn = partial(chat, model=OFFLINE_MODEL)   # offline batch, not the product's model
    book_text = "\n\n---\n\n".join(
        (c.get("normalized_text") or c.get("text") or "").strip() for c in chunks[:8])
    user = (f"## سؤال\n{q.body_md}\n\n## پاسخ رسمی (راهنمای تصحیح)\n{q.answer_md}\n\n"
            f"## متن کتاب درسی\n{book_text}")
    text = chat_fn([{"role": "system", "content": get_prompt("final_exam.explanation_system")},
                    {"role": "user", "content": user}],
                   max_tokens=1800, temperature=0.2, strict=True)
    return (text or "").strip() or None
