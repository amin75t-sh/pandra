#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""How facts recalled from earlier in a chat are shown to the model.

The tutor's memory (backend/app/services/tutor_memory) recalls them once a chat
outgrows the recent-message window; the router and both answer builders get the
same block, so they agree on what the conversation is about.
"""
from typing import List, Optional


def format_notes(notes: Optional[List[str]]) -> str:
    """A prompt block for `notes`, or "" when there are none."""
    lines = [f"- {n.strip()}" for n in (notes or []) if n and n.strip()]
    if not lines:
        return ""
    return ("یادداشت‌های بخش‌های قبلی همین گفتگو (پیام‌هایشان دیگر در تاریخچه نیست؛ "
            "برای فهمیدن منظور دانش‌آموز از آن‌ها استفاده کن):\n" + "\n".join(lines))
