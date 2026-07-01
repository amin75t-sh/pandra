#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Educational chunking + full metadata record building."""
import hashlib, datetime
from typing import List, Optional, Tuple

from ai.config import BOOK_META, CHAPTERS, TARGET_MAX, SMALL_TYPES
from ai.common.persian_text import normalize_persian_text

_NOW = datetime.datetime.now(datetime.timezone.utc).isoformat()

def _chapter_for(pdf_page_1based: int, printed_offset, chapters) -> Tuple[str, str]:
    """Map a pdf page to (chapter, title). When the book has no verified chapter
    map (chapters empty or offset unknown) we report "unknown" rather than guess."""
    if not chapters or printed_offset is None:
        return "unknown", ""
    printed = pdf_page_1based - printed_offset
    for ch in chapters:
        if ch["page_start"] <= printed <= ch["page_end"]:
            return str(ch["chapter"]), ch.get("title", "")
    return "front_matter", ""

def build_record(text: str, eq_text: Optional[str], block, page1: int,
                 typ: str, conf: float, needs_vision: bool, reasons: List[str],
                 printed_offset: int, seq: int,
                 book_meta: Optional[dict] = None,
                 chapters: Optional[list] = None,
                 math_text: Optional[str] = None) -> dict:
    """Build one chunk record. `book_meta`/`chapters` make this multi-book; when
    omitted they default to the primary BOOK_META (backward compatible).
    `math_text` is a geometry-reconstructed formula (math books) appended to the
    embedded text so 2D formulas become searchable/readable."""
    bm = book_meta or BOOK_META
    # default chapters: the configured shimi-3 CHAPTERS for the primary book, else none
    if chapters is None:
        chapters = ([{"chapter": str(n), "title": t, "page_start": lo, "page_end": hi}
                     for n, t, lo, hi in CHAPTERS]
                    if bm.get("book_id") == BOOK_META.get("book_id") else [])
    prefix = bm.get("chunk_id_prefix", "ch")
    chapter, ctitle = _chapter_for(page1, printed_offset, chapters)
    norm = normalize_persian_text(text)
    raw_id = f"{bm['source_file']}|p{page1}|{block.column_id}|{seq}|{norm[:30]}"
    cid = hashlib.md5(raw_id.encode("utf-8")).hexdigest()[:16]
    rec = {
        "id": f"{prefix}-{cid}",                # unique + traceable across books
        "book_id": bm.get("book_id", ""),
        "book": bm["book"],
        "grade": bm["grade"],
        "subject": bm["subject"],
        "chapter": chapter,
        "chapter_title": ctitle,
        "lesson": "",
        "section_title": norm.split("\n", 1)[0][:60],
        "page_start": page1,
        "page_end": page1,
        "type": typ,
        "text": text,
        "normalized_text": norm,
        "char_length": len(norm),
        "bbox": [round(block.x0, 1), round(block.y0, 1),
                 round(block.x1, 1), round(block.y1, 1)],
        "column_id": block.column_id,
        "reading_order": block.reading_order,
        "extraction_method": "vision_llm" if needs_vision else "text_pdf",
        "extraction_confidence": round(conf, 3),
        "needs_vision": needs_vision,
        "hard_page_reason": reasons,
        "source_file": bm["source_file"],
        # source-authority (traceability): stamped from book_meta so every chunk
        # carries where it came from and how much to trust it. Defaults for official
        # textbooks are filled by config.books._stamp_authority.
        "source_kind": bm.get("source_kind", "official_textbook"),
        "authority_rank": bm.get("authority_rank", 100),
        "canonical_book_id": bm.get("canonical_book_id", bm.get("book_id", "")),
        "is_official": bm.get("is_official", True),
        "created_at": _NOW,
    }
    if eq_text:
        rec["equation_text"] = eq_text
    if math_text:
        # store the reconstructed formula AND fold it into the embedded text
        # (appended at the end so the chunk id, derived from norm[:30], is stable)
        rec["math_text"] = math_text
        rec["normalized_text"] = norm + "\n[ریاضی] " + math_text
        rec["char_length"] = len(rec["normalized_text"])
    return rec

def create_educational_chunks(blocks_rendered: List[dict]) -> List[dict]:
    """
    Splits ONLY main_text prose that is too long, on line boundaries.
    Callouts/equations/questions/tables are kept whole (atomic educational units).
    """
    out = []
    for bu in blocks_rendered:
        typ, text = bu["type"], bu["text"].strip()
        if not text:
            continue
        if typ in SMALL_TYPES or len(text) <= TARGET_MAX:
            out.append(bu)
            continue
        lines = text.split("\n")
        buf, cur, parts = [], 0, []
        for ln in lines:
            buf.append(ln); cur += len(ln)
            if cur >= TARGET_MAX:
                parts.append("\n".join(buf)); buf, cur = [], 0
        if buf: parts.append("\n".join(buf))
        for i, p in enumerate(parts):
            nb = dict(bu); nb["text"] = p; nb["_part"] = i
            out.append(nb)
    return out
