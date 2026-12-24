#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reviewed page-map builder for primary textbooks.

Derives printed page numbers from header/footer numerals (including RTL
reordered digit pairs like «21» for page 12), fits a per-book offset from the
dominant evidence, and records front/back matter as structural. No number is
guessed from body text: only header/footer digits are evidence.
"""
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ai.primary.review import load_page_map

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_NUM_RE = re.compile(r"^(?:ص(?:فحه)?\s*[:.]?\s*)?([0-9]{1,4})$")
_TRIM = " .-–—()ـ[]|"


def _candidate_values(page) -> List[Tuple[int, int]]:
    """Return [(printed_candidate, y)] from top/bottom bands of a fitz page."""
    height = float(page.rect.height) or 1.0
    out: List[Tuple[int, int]] = []
    data = page.get_text("dict")
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            text = "".join(sp.get("text", "") for sp in line.get("spans", []))
            text = text.strip().translate(_FA_DIGITS).strip(_TRIM)
            match = _NUM_RE.match(text)
            if not match:
                continue
            y0, y1 = line["bbox"][1], line["bbox"][3]
            if not (y1 <= 0.13 * height or y0 >= 0.85 * height):
                continue
            digits = match.group(1)
            # RTL PDFs sometimes emit a two/four digit page number in visual
            # order ("21" for 12, "3434" for 3434 rejected by range later).
            for value in {int(digits), int(digits[::-1]) if digits[::-1] else 0}:
                if value >= 1:
                    out.append((value, int(y0)))
    return out


def scan_candidates(path: Path) -> Tuple[int, List[List[Tuple[int, int]]]]:
    import fitz
    doc = fitz.open(path)
    try:
        n = doc.page_count
        pages = [_candidate_values(doc[i]) for i in range(n)]
    finally:
        doc.close()
    return n, pages


def build_book_map(book, *, existing: Optional[Dict] = None) -> Dict:
    """Build a page map for `book`; returns dict + stats."""
    n, page_vals = scan_candidates(book.path)
    existing = existing or load_page_map(book.code)
    offsets: Counter = Counter()
    for pdf_page, vals in enumerate(page_vals, start=1):
        for value, _y in vals:
            if value <= n + 20:
                offset = value - pdf_page
                if abs(offset) <= 100:
                    offsets[offset] += 1
    if not offsets:
        raise ValueError(f"{book.code}: no header/footer page-number evidence")
    offset, score = offsets.most_common(1)[0]
    max_possible = sum(1 for vals in page_vals if vals)
    if score < max(5, int(0.35 * max_possible)):
        raise ValueError(f"{book.code}: weak page-number offset evidence ({score})")
    matched = [pdf for pdf, vals in enumerate(page_vals, start=1)
               if any(value == pdf + offset for value, _y in vals)]
    if not matched:
        raise ValueError(f"{book.code}: offset {offset} matched no page")
    start, end = min(matched), max(matched)
    # For negative offsets the first printed page may lack a footer/header
    # (chapter opener): extend backwards while the derived printed page >= 1.
    if offset < 0:
        while start > 1 and (start - 1) + offset >= 1:
            start -= 1
    # Being outside the printed-page range is NOT evidence of structural
    # (cover/TOC) status: many books carry educational content after the last
    # numbered page. Only explicitly reviewed structural pages are kept; other
    # pages outside the range get printed_page=None and a review status in
    # scan_page (never a guessed number and never silently deleted).
    structural = {int(p) for p in (existing.get("structural_pages") or [])}
    structural = sorted(p for p in structural if 1 <= p <= n)
    page_map = {
        "book_code": book.code,
        "printed_offset": offset,
        "segments": [{"from_pdf": start, "to_pdf": end, "offset": offset}],
        "exceptions": dict(existing.get("exceptions") or {}),
        "structural_pages": structural,
        "blank_pages": list(existing.get("blank_pages") or []),
        "reviewed_pages": list(existing.get("reviewed_pages") or []),
        "chapters": list(existing.get("chapters") or []),
        "lessons": list(existing.get("lessons") or []),
        "titles": dict(existing.get("titles") or {}),
        "evidence": {
            "method": "header_footer_numerals_v1",
            "matched_pages": len(matched),
            "score": score,
            "range": [start, end],
            "total_pages": n,
        },
    }
    return page_map
