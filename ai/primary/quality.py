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

    # ---- broken links & coverage by child spans ---------------------------
    from ai.primary.units import compute_content_hash

    unit_ids = [_get(u, "unit_id") for u in units]
    unit_id_set = set(unit_ids)
    unit_by_id = {_get(u, "unit_id"): u for u in units if _get(u, "unit_id")}
    figure_by_id = {_get(f, "figure_id"): f for f in figures if _get(f, "figure_id")}
    figure_ids = set(figure_by_id)
    page_keys = {(_get(p, "book_id"), int(_get(p, "pdf_page"))) for p in pages}
    broken: List[Dict] = []
    for uid, count in Counter(unit_ids).items():
        if count > 1:
            broken.append({"kind": "duplicate_unit_id", "unit_id": uid, "count": count})
    for fig_id, count in Counter(_get(f, "figure_id") for f in figures).items():
        if count > 1:
            broken.append({"kind": "duplicate_figure_id", "figure_id": fig_id, "count": count})

    covered_pages_by_book = defaultdict(set)
    parent_ref_counts = Counter()
    unit_span_pages: Dict[str, set] = {}
    hash_mismatches: List[Dict] = []

    for unit in units:
        uid = _get(unit, "unit_id")
        bid = _get(unit, "book_id")
        kind = _get(unit, "kind")
        parent_id = _get(unit, "parent_id")
        if parent_id is not None:
            parent_ref_counts[parent_id] += 1
            if parent_id not in unit_id_set:
                broken.append({"kind": "broken_parent", "unit_id": uid, "parent_id": parent_id})
        sp_pages = set()
        for span in (_get(unit, "spans") or []):
            pg = int(span.get("pdf_page", 0) or 0)
            key = (bid, pg)
            sp_pages.add(pg)
            if key not in page_keys:
                broken.append({"kind": "missing_page_reference", "unit_id": uid,
                               "book_id": key[0], "pdf_page": key[1]})
        if not sp_pages and _get(unit, "pdf_page"):
            sp_pages.add(int(_get(unit, "pdf_page")))
        unit_span_pages[uid] = sp_pages
        if kind != "section":
            covered_pages_by_book[bid].update(sp_pages)
        u_figs = list(_get(unit, "figure_ids") or [])
        for fig_id in u_figs:
            if fig_id not in figure_ids:
                broken.append({"kind": "broken_figure", "unit_id": uid, "figure_id": fig_id})
            else:
                fig_units = set(_get(figure_by_id[fig_id], "unit_ids") or [])
                if uid not in fig_units:
                    broken.append({"kind": "figure_link_asymmetric", "unit_id": uid,
                                   "figure_id": fig_id})
        expected_hash = compute_content_hash(
            raw_text=str(_get(unit, "raw_text") or ""),
            figure_ids=u_figs,
            parent_id=parent_id,
            kind=str(kind or "explanation"),
            exercise_no=_get(unit, "exercise_no"),
            part=_get(unit, "part"),
            spans=list(_get(unit, "spans") or []),
        )
        if _get(unit, "content_hash") and _get(unit, "content_hash") != expected_hash:
            hash_mismatches.append({"unit_id": uid, "book_id": bid})

    for unit in units:
        if _get(unit, "kind") == "section":
            uid = _get(unit, "unit_id")
            if parent_ref_counts.get(uid, 0) == 0:
                broken.append({"kind": "orphan_parent", "unit_id": uid,
                               "book_id": _get(unit, "book_id")})

    for fig in figures:
        fid = _get(fig, "figure_id")
        f_page = int(_get(fig, "pdf_page") or 0)
        cross_ok = bool(_get(fig, "cross_page_ref") and _get(fig, "cross_page_evidence"))
        for uid in (_get(fig, "unit_ids") or []):
            if uid not in unit_id_set:
                broken.append({"kind": "figure_unknown_unit", "figure_id": fid,
                               "unit_id": uid})
                continue
            u_figs = set(_get(unit_by_id[uid], "figure_ids") or [])
            if fid not in u_figs:
                broken.append({"kind": "figure_link_asymmetric", "figure_id": fid,
                               "unit_id": uid})
            if not cross_ok and f_page not in unit_span_pages.get(uid, set()):
                broken.append({"kind": "figure_link_outside_span", "figure_id": fid,
                               "unit_id": uid, "pdf_page": f_page})

    uncovered_content: List[Dict] = []
    for page in pages:
        if _get(page, "status") == "content":
            bid = _get(page, "book_id")
            pg = int(_get(page, "pdf_page") or 0)
            if pg not in covered_pages_by_book.get(bid, set()):
                uncovered_content.append({"book_id": bid, "pdf_page": pg})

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
        "broken_links": {"count": len(broken), "items": broken[:200]},
        "uncovered_content_pages": {"count": len(uncovered_content), "items": uncovered_content[:200]},
        "hash_mismatches": {"count": len(hash_mismatches), "items": hash_mismatches[:200]},
        "noise": {"count": len(noise_items), "items": noise_items[:200]},
        "duplicated_glyph_titles": {"count": len(title_items), "items": title_items},
        "ocr_corruption": {"count": len(ocr_items), "items": ocr_items},
        "review_pages": {"count": len(review_pages), "items": review_pages[:200]},
        "gates": {
            "g1_pages_complete": missing_total == 0 and duplicate_pages_total == 0 and len(uncovered_content) == 0,
            "g1_content_covered": len(uncovered_content) == 0,
            "g1_links_ok": len(broken) == 0,
            "g1_hashes_ok": len(hash_mismatches) == 0,
            "g1_review_pages": len(review_pages),
        },
    }


def write_qa_json(qa: Dict, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(qa, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
