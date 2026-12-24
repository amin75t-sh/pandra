#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reviewed page maps and title normalization for primary textbooks.

A printed page number is only ever emitted when a reviewed map under
`ai/primary/maps/<code>.json` supplies the offset/segment/exception. No number
is guessed from text. Title display and search keys are normalized separately
from the raw extracted text; the raw string is always preserved for review.
"""
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ai.primary.paths import PathEscapeError, safe_join

MAPS_DIR = Path(__file__).resolve().parent / "maps"
_CODE_RE = re.compile(r"^\d{3}$")
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "ى": "ی"})
_PERSIAN_LETTER = re.compile(r"([\u0621-\u064A])\1+")
_DEFAULT_MAP = {
    "printed_offset": None,
    "segments": [],
    "exceptions": {},
    "structural_pages": [],
    "blank_pages": [],
    "reviewed_pages": [],
    "chapters": [],
    "lessons": [],
    "titles": {},
}


def _undouble_persian(text: str) -> str:
    """Collapse corrupted repeated Persian letters while keeping «الله»."""
    placeholder = "\uE000"
    protected = text.replace("الله", placeholder)
    collapsed = _PERSIAN_LETTER.sub(r"\1", protected)
    return collapsed.replace(placeholder, "الله")


def normalize_title(raw: Optional[str]) -> Dict[str, Optional[str]]:
    """Return raw/display/search forms of a title or heading.

    Raw is preserved verbatim. Display folds Arabic/Persian variants, removes
    diacritics/tatweel and collapses duplicated extraction glyphs. Search is the
    folded form with whitespace collapsed (ZWNJ kept).
    """
    if raw is None:
        return {"raw": None, "display": None, "search": None}
    original = str(raw)
    text = _DIACRITICS.sub("", original)
    text = text.translate(_FOLD)
    # Common Persian PDF extraction artifact: «کلاس» -> «کالس» (lam-alef reorder).
    text = re.sub(r"(^|\s)کالس(?=\s|$)", r"\1کلاس", text)
    text = _undouble_persian(text)
    text = re.sub(r"\s+", " ", text).strip()
    return {"raw": original, "display": text, "search": text}


def load_page_map(code: str, maps_dir=None) -> Dict:
    """Load the reviewed map for a 3-digit book code; defaults when absent."""
    code = str(code)
    if not _CODE_RE.match(code):
        raise ValueError(f"invalid book code: {code!r}")
    directory = Path(maps_dir) if maps_dir is not None else MAPS_DIR
    try:
        path = safe_join(directory, f"{code}.json")
    except PathEscapeError:
        raise
    if not path.exists():
        return dict(_DEFAULT_MAP)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"page map for {code} must be a JSON object")
    if data.get("book_code") and str(data["book_code"]) != code:
        raise ValueError(f"page map book_code mismatch for {code}")
    merged = dict(_DEFAULT_MAP)
    merged.update(data)
    return merged


def _page_in_list(pdf_page: int, values) -> bool:
    for item in values or []:
        if isinstance(item, int) and item == pdf_page:
            return True
        if isinstance(item, str) and "-" in item:
            lo, hi = item.split("-", 1)
            try:
                if int(lo) <= pdf_page <= int(hi):
                    return True
            except ValueError:
                continue
        if isinstance(item, dict):
            try:
                if int(item.get("from_pdf", 0)) <= pdf_page <= int(item.get("to_pdf", 0)):
                    return True
            except (TypeError, ValueError):
                continue
    return False


def resolve_printed_page(pdf_page: int, page_map: Optional[Dict]) -> Optional[int]:
    """Resolve printed page from reviewed exceptions/segments/offset; else None."""
    if not page_map:
        return None
    exceptions = page_map.get("exceptions") or {}
    key = str(pdf_page)
    if key in exceptions:
        value = exceptions[key]
        return int(value) if isinstance(value, int) and value >= 1 else None
    if isinstance(exceptions.get(pdf_page), int):
        return exceptions[pdf_page] if exceptions[pdf_page] >= 1 else None
    segments = page_map.get("segments") or []
    if segments:
        for seg in segments:
            try:
                if int(seg["from_pdf"]) <= pdf_page <= int(seg["to_pdf"]):
                    offset = seg.get("offset")
                    if offset is None:
                        return None
                    result = pdf_page + int(offset)
                    return result if result >= 1 else None
            except (KeyError, TypeError, ValueError):
                continue
        return None
    offset = page_map.get("printed_offset")
    if offset is None:
        return None
    result = pdf_page + int(offset)
    return result if result >= 1 else None


def _range_lookup(pdf_page: int, entries: List[Dict], id_key: str) -> Optional[str]:
    for entry in entries or []:
        try:
            lo = int(entry.get("from_pdf"))
            hi = int(entry.get("to_pdf", lo))
        except (TypeError, ValueError):
            continue
        if lo <= pdf_page <= hi:
            value = entry.get(id_key)
            return str(value) if value is not None else None
    return None


def resolve_structure(pdf_page: int, page_map: Optional[Dict]) -> Tuple[Optional[str], Optional[str]]:
    if not page_map:
        return None, None
    return (
        _range_lookup(pdf_page, page_map.get("chapters") or [], "chapter_id"),
        _range_lookup(pdf_page, page_map.get("lessons") or [], "lesson_id"),
    )


def resolve_title(pdf_page: int, page_map: Optional[Dict], detected_raw: Optional[str]) -> Dict[str, Optional[str]]:
    """Reviewed title override for a page, else normalized detected heading."""
    titles = (page_map or {}).get("titles") or {}
    entry = titles.get(str(pdf_page)) or titles.get(pdf_page)
    if isinstance(entry, dict):
        raw = entry.get("raw_title", detected_raw)
        normalized = normalize_title(raw)
        display = entry.get("display_title") or normalized["display"]
        search = entry.get("search_title") or normalized["search"]
        return {"raw": raw, "display": display, "search": search}
    return normalize_title(detected_raw)


def structural_page(pdf_page: int, page_map: Optional[Dict]) -> bool:
    return _page_in_list(pdf_page, (page_map or {}).get("structural_pages"))


def blank_page(pdf_page: int, page_map: Optional[Dict]) -> bool:
    return _page_in_list(pdf_page, (page_map or {}).get("blank_pages"))


def reviewed_page(pdf_page: int, page_map: Optional[Dict]) -> bool:
    return _page_in_list(pdf_page, (page_map or {}).get("reviewed_pages"))
