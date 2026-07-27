#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persian text normalization and RTL line repair (for non-equation prose lines)."""
import re
from typing import List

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

def fix_rtl_units(units: List[str]) -> str:
    """Visual-order glyph units -> logical Persian reading order (prose lines).

    A unit is ONE glyph as the PDF emits it, which is not always one character: a
    ligature glyph maps through the font's ToUnicode table to several characters
    that are already in LOGICAL order ('لا', and font-specific pairs like 'نم').
    Reversing such a unit character-by-character transposes it — that is how
    'نماد' became 'مناد' and 'کالا' became 'کاال' across the whole corpus. So the
    reversal happens at unit granularity and each unit's own text is kept intact.
    """
    logical = "".join(reversed(units))
    return _LATIN_RUN.sub(lambda m: m.group(0)[::-1], logical)

def fix_rtl_line(visual: str) -> str:
    """String-level fallback for callers with no glyph data (each char is a unit).

    Prefer fix_rtl_units() wherever the pdfplumber chars are still at hand: this
    form cannot see ligature boundaries and will transpose them.
    """
    return fix_rtl_units(list(visual))
