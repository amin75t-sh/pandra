#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persian text normalization and RTL line repair (for non-equation prose lines)."""
import re

_AR_FIX = {
    "ي": "ی", "ك": "ک", "ﻻ": "لا", "ة": "ه",
    "ۀ": "هٔ", "أ": "ا", "إ": "ا", "ؤ": "و",
    "‌": "‌",  # keep ZWNJ (نیم‌فاصله)
}
_TATWEEL = "ـ"

# Runs of Latin/number/scientific glyphs that must stay LTR after we reverse a line.
_LATIN_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.,()\[\]=+\-/×·°%]*")

def normalize_persian_text(t: str) -> str:
    """Light, safe normalization. Does NOT touch Latin/scientific notation."""
    for a, b in _AR_FIX.items():
        t = t.replace(a, b)
    t = t.replace(_TATWEEL, "")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    return t.strip()

def fix_rtl_line(visual: str) -> str:
    """Visual-order line -> logical Persian reading order (for prose lines)."""
    logical = visual[::-1]
    return _LATIN_RUN.sub(lambda m: m.group(0)[::-1], logical)
