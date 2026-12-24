#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quality assessment (QA) for Primary V2 extraction, OCR and index links."""
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional

_REPLACEMENT = "\ufffd"
_CONTROL_RE = re.compile(r"[\x00-\x06\x07\x08\x0b\x0c\x0e-\x1f]")
_DUP_GLYPH_RE = re.compile(r"([\u0621-\u063A\u0641-\u064A])\1{2,}")
_PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")
FRACTION_HINT_RE = re.compile(r"(^|\n)\s*[0-9۰-۹]{1,2}\s*\n\s*[0-9۰-۹]{1,2}(\n|$)")


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def detect_text_noise(text: str) -> List[str]:
    """Reasons a text looks extraction-damaged (ordered list, possibly empty)."""
    if not text:
        return []
    reasons: List[str] = []
    if _REPLACEMENT in text:
        reasons.append("replacement_char")
    if _CONTROL_RE.search(text):
        reasons.append("control_char")
    if _DUP_GLYPH_RE.search(text):
        reasons.append("duplicated_glyphs")
    visible = re.sub(r"\s+", "", text)
    if len(visible) >= 20:
        persian = len(_PERSIAN_RE.findall(visible))
        if persian / len(visible) < 0.15:
            reasons.append("low_persian_ratio")
    return reasons


def ocr_text_failure_reasons(text: Optional[str], confidence: Optional[float],
                             min_confidence: float = 0.75) -> List[str]:
    """Post-OCR quality gate: low confidence, replacement/control noise, garble."""
    reasons: List[str] = []
    if text is None or not str(text).strip():
        reasons.append("empty_ocr_text")
    if confidence is None or float(confidence) < min_confidence:
        reasons.append("low_ocr_confidence")
    if text:
        noise = detect_text_noise(str(text))
        if "replacement_char" in noise:
            reasons.append("ocr_replacement_char")
        if "control_char" in noise:
            reasons.append("ocr_control_char")
        if "duplicated_glyphs" in noise:
            reasons.append("ocr_duplicated_glyphs")
    return reasons


def _dedupe(items: Iterable[Dict], key_fields) -> List[Dict]:
    seen = set()
    out = []
    for item in items:
        key = tuple(item.get(k) for k in key_fields)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def build_qa(books: Iterable, pages: Iterable, units: Iterable, figures: Iterable,
             ocr_regions: Optional[Iterable] = None,
             failures: Optional[Iterable] = None) -> Dict:
    """Build the QA report: coverage, broken links, noise, titles, OCR, gates."""
    books = list(books)
    pages = list(pages)
    units = list(units)
    figures = list(figures)
    ocr_regions = list(ocr_regions or [])
    failures = list(failures or [])

    units_by_book = defaultdict(list)
    for unit in units:
        units_by_book[_get(unit, "book_id")].append(unit)
    figures_by_book = defaultdict(list)
    for fig in figures:
        figures_by_book[_get(fig, "book_id")].append(fig)

    pages_by_book = defaultdict(list)
    for page in pages:
        pages_by_book[_get(page, "book_id")].append(page)

    coverage_books: Dict[str, Dict] = {}
    missing_total = 0
    duplicate_pages_total = 0
    status_counts = Counter()
    for book in books:
        book_id = _get(book, "book_id")
        expected = int(_get(book, "pages", 0) or 0)
        book_pages = pages_by_book.get(book_id, [])
        nums = [int(_get(p, "pdf_page")) for p in book_pages]
        dup_pages = sorted(n for n, c in Counter(nums).items() if c > 1)
        present = set(nums)
        missing = [n for n in range(1, expected + 1) if n not in present] if expected else []
        extra = sorted(n for n in present if expected and (n < 1 or n > expected))
        missing_total += len(missing)
        duplicate_pages_total += len(dup_pages)
        for page in book_pages:
            status_counts[_get(page, "status") or "unknown"] += 1
        coverage_books[book_id] = {
            "expected_pages": expected,
            "pages_seen": len(present),
            "missing_pages": missing,
            "duplicate_pages": dup_pages,
            "extra_pages": extra,
            "coverage_pct": round(100.0 * len(present) / expected, 2) if expected else 0.0,
            "statuses": dict(sorted(Counter(
                _get(p, "status") or "unknown" for p in book_pages).items())),
        }
    total_expected = sum(c["expected_pages"] for c in coverage_books.values())
    total_seen = sum(c["pages_seen"] for c in coverage_books.values())

    # ---- broken links -----------------------------------------------------
    unit_ids = [_get(u, "unit_id") for u in units]
    unit_id_set = set(unit_ids)
    figure_ids = {_get(f, "figure_id") for f in figures}
    page_keys = {(_get(p, "book_id"), int(_get(p, "pdf_page"))) for p in pages}
    broken: List[Dict] = []
    for uid, count in Counter(unit_ids).items():
        if count > 1:
            broken.append({"kind": "duplicate_unit_id", "unit_id": uid, "count": count})
    for fig_id, count in Counter(_get(f, "figure_id") for f in figures).items():
        if count > 1:
            broken.append({"kind": "duplicate_figure_id", "figure_id": fig_id, "count": count})
    for unit in units:
        uid = _get(unit, "unit_id")
        parent_id = _get(unit, "parent_id")
        if parent_id is not None and parent_id not in unit_id_set:
            broken.append({"kind": "broken_parent", "unit_id": uid, "parent_id": parent_id})
        for fig_id in (_get(unit, "figure_ids") or []):
            if fig_id not in figure_ids:
                broken.append({"kind": "broken_figure", "unit_id": uid, "figure_id": fig_id})
        for span in (_get(unit, "spans") or []):
            key = (_get(unit, "book_id"), int(span.get("pdf_page", 0)))
            if key not in page_keys:
                broken.append({"kind": "missing_page_reference", "unit_id": uid,
                               "book_id": key[0], "pdf_page": key[1]})
    for fig in figures:
        for uid in (_get(fig, "unit_ids") or []):
            if uid not in unit_id_set:
                broken.append({"kind": "figure_unknown_unit", "figure_id": _get(fig, "figure_id"),
                               "unit_id": uid})
    broken = _dedupe(broken, ("kind", "unit_id", "parent_id", "figure_id", "book_id", "pdf_page"))

    # ---- noise ------------------------------------------------------------
    noise_items: List[Dict] = []
    for unit in units:
        reasons = detect_text_noise(_get(unit, "raw_text") or "")
        if reasons:
            noise_items.append({"target": "unit", "unit_id": _get(unit, "unit_id"),
                                "reasons": reasons})
    for page in pages:
        text = "\n".join(
            str(b.get("text") or "") for b in (_get(page, "blocks") or [])
            if isinstance(b, dict) and b.get("kind") == "text")
        reasons = detect_text_noise(text)
        if reasons:
            noise_items.append({"target": "page", "book_id": _get(page, "book_id"),
                                "pdf_page": _get(page, "pdf_page"), "reasons": reasons})
    for region in ocr_regions:
        reasons = detect_text_noise(region.get("ocr_raw") or "")
        if reasons:
            noise_items.append({"target": "ocr_region", "region_id": region.get("region_id"),
                                "book_id": region.get("book_id"),
                                "pdf_page": region.get("pdf_page"), "reasons": reasons})

    # ---- duplicated-glyph titles -----------------------------------------
    title_items: List[Dict] = []
    for page in pages:
        raw = _get(page, "title_raw")
        if raw and _DUP_GLYPH_RE.search(str(raw)):
            from ai.primary.review import normalize_title
            norm = normalize_title(raw)
            title_items.append({
                "book_id": _get(page, "book_id"), "pdf_page": _get(page, "pdf_page"),
                "printed_page": _get(page, "printed_page"), "raw_title": raw,
                "display_title": _get(page, "title_display") or norm["display"],
                "search_title": _get(page, "title_search") or norm["search"],
            })

    # ---- OCR corruption ---------------------------------------------------
    ocr_items: List[Dict] = []
    for fail in failures:
        ocr_items.append({"source": "failure", **dict(fail)})
    for region in ocr_regions:
        if region.get("status") == "review" or region.get("failure_reason"):
            ocr_items.append({"source": "region", "region_id": region.get("region_id"),
                              "book_id": region.get("book_id"),
                              "pdf_page": region.get("pdf_page"),
                              "reason": region.get("failure_reason")})
    ocr_items = _dedupe(ocr_items, ("region_id", "reason", "pdf_page"))

    review_pages = [{"book_id": _get(p, "book_id"), "pdf_page": _get(p, "pdf_page"),
                     "status": _get(p, "status")}
                    for p in pages if _get(p, "status") in ("review", "error")]

    return {
        "schema_version": 1,
        "coverage": {
            "expected_pages_total": total_expected,
            "pages_seen_total": total_seen,
            "missing_pages_total": missing_total,
            "duplicate_pages_total": duplicate_pages_total,
            "coverage_pct": round(100.0 * total_seen / total_expected, 2) if total_expected else 0.0,
            "status_counts": dict(sorted(status_counts.items())),
            "g1_pages_complete": missing_total == 0 and duplicate_pages_total == 0,
            "books": coverage_books,
        },
        "broken_links": {"count": len(broken), "items": broken},
        "noise": {"count": len(noise_items), "items": noise_items[:200]},
        "duplicated_glyph_titles": {"count": len(title_items), "items": title_items},
        "ocr_corruption": {"count": len(ocr_items), "items": ocr_items},
        "review_pages": {"count": len(review_pages), "items": review_pages[:200]},
        "gates": {
            "g1_pages_complete": missing_total == 0 and duplicate_pages_total == 0,
            "g1_links_ok": len(broken) == 0,
            "g1_review_pages": len(review_pages),
        },
    }


def write_qa_json(qa: Dict, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(qa, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
