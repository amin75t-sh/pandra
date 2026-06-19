#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Classify a rendered block into an educational content type."""
import re
from ai.config import CALLOUT_HEADINGS

def classify_block_type(text: str, is_sidebar: bool, has_equation: bool) -> str:
    head = text.strip()[:40]
    for needle, typ in CALLOUT_HEADINGS:
        if needle in head or needle in text[:60]:
            return typ
    if has_equation and len(re.findall(r"[→⇌]", text)) >= 1:
        return "equation"
    if is_sidebar:
        return "sidebar"
    return "main_text"
