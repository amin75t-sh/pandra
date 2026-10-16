#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Page-range asks: «۲۰ صفحهٔ اول کتاب رو توضیح بده», «صفحه ۳۰ تا ۴۰».

Similarity search cannot answer these — "the first twenty pages" embeds close
to nothing in particular, so whatever book ranked best won (a grade-11 learner
got شیمی ۱). A page range is metadata, so it is read straight from the book:
the chunks whose page falls in the range, in reading order.

Learners count pages the way the book prints them; chunks carry the PDF page
(`page_start`). The book's `printed_offset` converts one to the other. Several
books have none verified, so the offset is then read off the page-number
footers the chunks themselves contain; when that is inconclusive the PDF page
is used as is.

Public API:
    detect_page_range(text) -> (first, last) | None     # printed pages
    page_window(store, books, first, last) -> PageWindow | None
"""
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ai.common.logging import get_logger

log = get_logger("ai.rag.page_range")

# Text budget for one answer. Twenty pages are ~45k characters; the answer is
# grounded in the first pages that fit and says where to continue from.
PAGE_BUDGET_CHARS = int(os.environ.get("RAG_PAGE_BUDGET_CHARS", "12000"))
# A range wider than this is clamped: nobody is taught 200 pages in one reply.
MAX_SPAN = 60

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_NUMBER_WORDS = {
    "یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7,
    "هشت": 8, "نه": 9, "ده": 10, "پانزده": 15, "بیست": 20, "سی": 30,
    "چهل": 40, "پنجاه": 50,
}
# Whole words only: \w matches Persian letters, so «ده» would otherwise match
# inside «بده» and «نه» inside «نهایی».
_NUM = (r"((?<!\d)\d{1,3}(?!\d)|(?<!\w)(?:"
        + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")(?!\w))")
# «صفحه», «صفحه‌ی», «صفحهٔ», «صفحات», «صفحه‌های» — after folding ZWNJ/ٔ away.
_PAGE = r"(?:صفحات|صفحه\s*(?:ها|های|ی)?)"
_TO = r"\s*(?:تا|الی|-|–|—)\s*(?:" + _PAGE + r"\s*)?"
_FIRST = r"(?:اول|نخست|ابتدا|ابتدایی|اولیه|اولش)"

_RANGE_RE = re.compile(_PAGE + r"\s*" + _NUM + _TO + _NUM)
# «۵ صفحهٔ اول فصل ۲» counts from a chapter, not the book — left to search.
_FIRST_N_RE = re.compile(_NUM + r"\s*" + _PAGE + r"\s*(?:ی\s*)?" + _FIRST
                         + r"(?!\s*(?:فصل|درس))")
_SINGLE_RE = re.compile(_PAGE + r"\s*" + _NUM + r"(?!\d)")


def _fold(text: str) -> str:
    text = str(text or "").translate(_FA_DIGITS)
    text = text.replace("‌", " ").replace("ٔ", "").replace("ي", "ی").replace("ك", "ک")
    return " ".join(text.split())


def _num(token: str) -> int:
    return int(token) if token.isdigit() else _NUMBER_WORDS[token]


def detect_page_range(text: str) -> Optional[Tuple[int, int]]:
    """The printed pages `text` asks about, as (first, last), else None."""
    folded = _fold(text)
    if not folded:
        return None
    m = _RANGE_RE.search(folded)
    if m:
        first, last = sorted((_num(m.group(1)), _num(m.group(2))))
    else:
        m = _FIRST_N_RE.search(folded)
        if m:
            first, last = 1, _num(m.group(1))
        else:
            m = _SINGLE_RE.search(folded)
            if not m:
                return None
            first = last = _num(m.group(1))
    if first < 1:
        return None
    return first, min(last, first + MAX_SPAN - 1)


# ---- printed page -> PDF page ------------------------------------------------
_offset_cache: Dict[str, int] = {}


def _footer_offset(chunks: List[Dict]) -> Optional[int]:
    """`pdf_page - printed_page`, read off the bare page numbers that open or
    close a page's text. Needs a clear majority, or it is not trusted."""
    pages: Dict[int, List[str]] = {}
    for c in sorted(chunks, key=_reading_key):
        pages.setdefault(c.get("page_start") or 0, []).extend(
            str(c.get("text") or c.get("normalized_text") or "").split("\n"))
    votes = Counter()
    for page, lines in pages.items():
        lines = [line.strip().translate(_FA_DIGITS) for line in lines if line.strip()]
        for line in lines[:2] + lines[-3:]:
            if re.fullmatch(r"\d{1,3}", line) and 0 < int(line) <= page:
                votes[page - int(line)] += 1
    if not votes:
        return None
    offset, n = votes.most_common(1)[0]
    if n < 5 or n / sum(votes.values()) < 0.6:
        return None
    return offset


def printed_offset(book: Dict, chunks: List[Dict]) -> int:
    """The book's verified offset, else the one its footers agree on, else 0."""
    if book.get("printed_offset") is not None:
        return int(book["printed_offset"])
    key = book.get("book_id") or ""
    if key not in _offset_cache:
        found = _footer_offset(chunks)
        log.info("page_range: %s has no printed_offset; footers say %s", key, found)
        _offset_cache[key] = found or 0
    return _offset_cache[key]


# ---- the window ----------------------------------------------------------------
def _reading_key(c: Dict):
    return (c.get("page_start") or 0, str(c.get("column_id") or ""),
            c.get("reading_order") or 0)


@dataclass
class PageWindow:
    book: str
    first: int                 # printed pages asked for
    last: int
    covered_last: int          # last printed page the hits fully include
    hits: List[Dict] = field(default_factory=list)

    @property
    def truncated(self) -> bool:
        return self.covered_last < self.last


def page_window(store, books: List[Dict], first: int, last: int,
                budget_chars: Optional[int] = None) -> Optional[PageWindow]:
    """The chunks of printed pages `first..last` of the first book in `books`
    that has any, in reading order and within `budget_chars`.

    Whole pages only: a page that would overflow the budget ends the window (the
    first page is always kept, cut to the budget), so «continue from page N»
    never skips half a page."""
    budget_chars = budget_chars or PAGE_BUDGET_CHARS
    for book in books:
        chunks = [c for c in store.get_payloads(where={"book_id": book["book_id"]})
                  if (c.get("normalized_text") or "").strip()]
        if not chunks:
            continue
        offset = printed_offset(book, chunks)
        lo, hi = first + offset, last + offset
        in_range = sorted((c for c in chunks if lo <= (c.get("page_start") or 0) <= hi),
                          key=_reading_key)
        if not in_range:
            continue
        by_page: Dict[int, List[Dict]] = {}
        for c in in_range:
            by_page.setdefault(c["page_start"], []).append(c)
        hits: List[Dict] = []
        used = 0
        covered = first - 1
        for page in sorted(by_page):
            size = sum(len(c["normalized_text"]) for c in by_page[page])
            if hits and used + size > budget_chars:
                break
            for c in by_page[page]:
                if used >= budget_chars:
                    break
                hits.append({"payload": c, "score": None})
                used += len(c["normalized_text"])
            covered = page - offset
        if covered == max(by_page) - offset:
            covered = last      # the rest of the range has no text (blank/figure pages)
        log.info("page_range: %s pages %d-%d (pdf %d-%d): %d chunk(s), %d chars, "
                 "covered to %d", book.get("book_id"), first, last, lo, hi,
                 len(hits), used, covered)
        return PageWindow(book=book.get("book") or "", first=first, last=last,
                          covered_last=covered, hits=hits)
    return None
