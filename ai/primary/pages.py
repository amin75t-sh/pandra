#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Page ledger for Primary V2: one Page row per PDF page, no exceptions."""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple

from ai.primary.layout import LayoutResult, extract_page_layout
from ai.primary.review import (
    blank_page, load_page_map, resolve_printed_page, resolve_structure,
    resolve_title, reviewed_page, structural_page,
)

SEVERE_REASONS = frozenset({
    "broken_fraction", "block_error", "extract_error",
    "multi_column_ambiguous", "duplicated_glyphs", "low_text",
})


@dataclass
class Page:
    book_id: str
    pdf_page: int
    printed_page: Optional[int]
    chapter_id: Optional[str]
    lesson_id: Optional[str]
    status: str
    reasons: List[str]
    method: str
    review_status: str
    blocks: List[Dict] = field(default_factory=list)
    title_raw: Optional[str] = None
    title_display: Optional[str] = None
    title_search: Optional[str] = None
    source_sha256: str = ""
    width: float = 0.0
    height: float = 0.0

    def to_dict(self) -> Dict:
        return {
            "book_id": self.book_id,
            "pdf_page": self.pdf_page,
            "printed_page": self.printed_page,
            "chapter_id": self.chapter_id,
            "lesson_id": self.lesson_id,
            "status": self.status,
            "reasons": list(self.reasons),
            "method": self.method,
            "review_status": self.review_status,
            "blocks": self.blocks,
            "title_raw": self.title_raw,
            "title_display": self.title_display,
            "title_search": self.title_search,
            "source_sha256": self.source_sha256,
            "width": self.width,
            "height": self.height,
        }


def _dedupe(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    for value in values:
        if value and value not in out:
            out.append(value)
    return out


def _first_heading(layout: LayoutResult) -> Optional[str]:
    for block in layout.blocks:
        if block.kind == "text" and block.is_heading and block.text.strip():
            return block.text.strip()
    return None


def scan_page(fitz_page, book, pdf_page: int, page_map: Optional[Dict] = None,
              extractor: Optional[Callable] = None) -> Page:
    """Classify one PDF page and attach reviewed metadata."""
    extract = extractor or extract_page_layout
    width = float(getattr(fitz_page, "rect").width) if hasattr(fitz_page, "rect") else 0.0
    height = float(getattr(fitz_page, "rect").height) if hasattr(fitz_page, "rect") else 0.0
    chapter_id, lesson_id = resolve_structure(pdf_page, page_map)
    printed = resolve_printed_page(pdf_page, page_map)

    try:
        layout = extract(fitz_page)
    except Exception:  # noqa: BLE001 -- the ledger must still account for the page
        return Page(
            book_id=book.book_id, pdf_page=pdf_page, printed_page=printed,
            chapter_id=chapter_id, lesson_id=lesson_id, status="error",
            reasons=["extract_error"], method="error", review_status="needs_review",
            blocks=[], source_sha256=book.sha256, width=width, height=height,
        )

    layout = layout or LayoutResult()
    raw_text = (layout.text or "").strip()
    blocks = [b.to_dict() if hasattr(b, "to_dict") else dict(b) for b in layout.blocks]
    reasons: List[str] = list(layout.warnings or [])
    for block in layout.blocks:
        reasons.extend(getattr(block, "warnings", []) or [])
        reasons.extend(getattr(block, "errors", []) or [])
    reasons = _dedupe(reasons)

    has_images = bool(getattr(layout, "image_count", 0) or getattr(layout, "has_drawings", False))
    if not raw_text:
        if has_images:
            status, method = "review", "image_only"
            reasons = _dedupe(["image_only"] + reasons)
        else:
            status, method = "blank", "blank"
            reasons = _dedupe(["blank"] + reasons)
    else:
        method = "text_pdf"
        status = "content"
        if len(raw_text) < 5:
            reasons = _dedupe(reasons + ["low_text"])
        if any(r in SEVERE_REASONS for r in reasons):
            status = "review"

    title_info = resolve_title(pdf_page, page_map, _first_heading(layout))

    # Reviewed map overlay: structural/blank declarations come from a human map.
    if structural_page(pdf_page, page_map) and status != "error":
        status = "structural"
    elif blank_page(pdf_page, page_map) and status != "error":
        status = "blank"
    elif (printed is None and status == "content" and page_map is not None
          and (page_map.get("segments") or page_map.get("printed_offset") is not None)):
        # Outside the evidence-backed printed-page segments: the page may be
        # real educational content (e.g. final lessons), so keep its blocks but
        # mark it for review with no guessed printed number.
        status = "review"
        reasons = _dedupe(reasons + ["printed_page_unresolved"])

    if status in ("structural", "blank") and (structural_page(pdf_page, page_map)
                                              or blank_page(pdf_page, page_map)):
        review_status = "reviewed"
    elif reviewed_page(pdf_page, page_map):
        review_status = "reviewed"
    elif status in ("review", "error"):
        review_status = "needs_review"
    else:
        review_status = "auto"

    return Page(
        book_id=book.book_id, pdf_page=pdf_page, printed_page=printed,
        chapter_id=chapter_id, lesson_id=lesson_id, status=status,
        reasons=reasons, method=method, review_status=review_status,
        blocks=blocks, title_raw=title_info.get("raw"),
        title_display=title_info.get("display"), title_search=title_info.get("search"),
        source_sha256=book.sha256, width=width, height=height,
    )


def scan_book(book, *, maps_dir=None, extractor: Optional[Callable] = None,
              pdf_page_map: Optional[Dict] = None) -> Iterator[Page]:
    """Yield exactly one Page for every PDF page of `book`, in order."""
    import fitz

    page_map = pdf_page_map if pdf_page_map is not None else load_page_map(book.code, maps_dir)
    doc = fitz.open(book.path)
    try:
        for index in range(doc.page_count):
            yield scan_page(doc[index], book, index + 1, page_map, extractor)
    finally:
        doc.close()


def index_pages(pages: Iterable[Page]) -> Dict[Tuple[str, int], Page]:
    """Map `(book_code, pdf_page)` -> Page (code is the trailing 3 digits)."""
    out: Dict[Tuple[str, int], Page] = {}
    for page in pages:
        code = page.book_id.rsplit("_", 1)[-1]
        out[(code, page.pdf_page)] = page
    return out


def write_pages_jsonl(pages: Iterable[Page], path: Path) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    count = 0
    with open(tmp, "w", encoding="utf-8") as fh:
        for page in pages:
            row = page.to_dict() if hasattr(page, "to_dict") else dict(page)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    os.replace(tmp, path)
    return count


def read_pages_jsonl(path: Path) -> List[Dict]:
    rows: List[Dict] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows
