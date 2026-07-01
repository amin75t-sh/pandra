#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Classify a rendered block into an educational content type."""
import re
from ai.config import CALLOUT_HEADINGS

def classify_block_type(text: str, is_sidebar: bool, has_equation: bool,
                        is_math: bool = False) -> str:
    head = text.strip()[:40]
    for needle, typ in CALLOUT_HEADINGS:
        if needle in head or needle in text[:60]:
            # in math books a solved "مثال" is a worked example (kept whole with its
            # full solution steps); chemistry keeps the lighter "example" type.
            if is_math and typ == "example":
                return "worked_example"
            return typ
    # chemistry-style reaction equations (directional arrows)
    if has_equation and len(re.findall(r"[→⇌]", text)) >= 1:
        return "equation"
    if is_sidebar:
        return "sidebar"
    return "main_text"
