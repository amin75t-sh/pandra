#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Multi-book registry and book lookup helpers.

The knowledge base can hold several books across grades/subjects. Only books that
physically exist are listed here. Chapter/page detail is included ONLY where it has
been verified; for not-yet-extracted books we leave chapters=[] so the system never
invents structure it cannot back up.

`grade` keeps the numeric convention already stamped into the indexed chunks
("10"/"11"/"12") so retrieval filters keep matching; `grade_label` is the
human-readable Persian ordinal for display.

Per-book extraction fields:
  pdf_filename     : the actual file inside ai/books/ (extraction reads this)
  chunk_id_prefix  : keeps chunk ids unique + traceable across books
  printed_offset   : pdf_page - printed_page; only set when verified, else None
"""
import os as _os

from .constants import BOOK_META, CHAPTERS
from .paths import BOOKS_DIR

BOOKS_META = [
    {
        "book_id": "shimi_10",
        "book": "شیمی ۱",
        "grade": "10",
        "grade_label": "دهم",
        "subject": "شیمی",
        "source_file": "shimi(1)-1404.pdf",
        "pdf_filename": "shimi(1)-1404.pdf",
        "chunk_id_prefix": "sh1",
        "printed_offset": None,   # unknown -> chapters reported as "unknown" (no invention)
        "chapters": [],           # not yet extracted; do not invent chapters/pages
    },
    {
        "book_id": "shimi_11",
        "book": "شیمی ۲",
        "grade": "11",
        "grade_label": "یازدهم",
        "subject": "شیمی",
        "source_file": "shimi(2)-1404.pdf",
        "pdf_filename": "shimi(2)-1404.pdf",
        "chunk_id_prefix": "sh2",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": BOOK_META["book_id"],
        "book": BOOK_META["book"],
        "grade": BOOK_META["grade"],
        "grade_label": BOOK_META["grade_label"],
        "subject": BOOK_META["subject"],
        "source_file": BOOK_META["source_file"],
        "pdf_filename": "shimi(3)-1404.pdf",   # actual file in ai/books/
        "chunk_id_prefix": "sh3",              # matches already-indexed shimi 3 chunk ids
        "printed_offset": 9,
        "chapters": [
            {"chapter": str(n), "title": t, "page_start": lo, "page_end": hi}
            for n, t, lo, hi in CHAPTERS
        ],
    },
    # ---- ریاضی (math) -- PDFs live in ai/books/math/ ; chapters not yet verified
    {
        "book_id": "riazi_10",
        "book": "ریاضی ۱",
        "grade": "10",
        "grade_label": "دهم",
        "subject": "ریاضی",
        "source_file": "riazi(1)-1404.pdf",
        "pdf_filename": "math/riazi(1)-1404.pdf",
        "chunk_id_prefix": "ri1",
        "printed_offset": 6,                    # verified from page-number footers
        # chapters transcribed from the book's printed فهرست (printed pages)
        "chapters": [
            {"chapter": "1", "title": "مجموعه، الگو و دنباله", "page_start": 1, "page_end": 28},
            {"chapter": "2", "title": "مثلثات", "page_start": 29, "page_end": 47},
            {"chapter": "3", "title": "توان‌های گویا و عبارت‌های جبری", "page_start": 48, "page_end": 69},
            {"chapter": "4", "title": "معادله‌ها و نامعادله‌ها", "page_start": 70, "page_end": 94},
            {"chapter": "5", "title": "تابع", "page_start": 95, "page_end": 118},
            {"chapter": "6", "title": "شمارش، بدون شمردن", "page_start": 119, "page_end": 141},
            {"chapter": "7", "title": "آمار و احتمال", "page_start": 142, "page_end": 999},
        ],
    },
    {
        "book_id": "riazi_11",
        "book": "ریاضی ۲",
        "grade": "11",
        "grade_label": "یازدهم",
        "subject": "ریاضی",
        "source_file": "riazi(2)-1404.pdf",
        "pdf_filename": "math/riazi(2)-1404.pdf",
        "chunk_id_prefix": "ri2",
        "printed_offset": 8,                    # verified from page-number footers
        "chapters": [
            {"chapter": "1", "title": "هندسهٔ تحلیلی و جبر", "page_start": 1, "page_end": 24},
            {"chapter": "2", "title": "هندسه", "page_start": 25, "page_end": 46},
            {"chapter": "3", "title": "تابع", "page_start": 47, "page_end": 70},
            {"chapter": "4", "title": "مثلثات", "page_start": 71, "page_end": 94},
            {"chapter": "5", "title": "توابع نمایی و لگاریتمی", "page_start": 95, "page_end": 118},
            {"chapter": "6", "title": "حد و پیوستگی", "page_start": 119, "page_end": 142},
            {"chapter": "7", "title": "آمار و احتمال", "page_start": 143, "page_end": 999},
        ],
    },
    {
        "book_id": "riazi_12",
        "book": "ریاضی ۳",
        "grade": "12",
        "grade_label": "دوازدهم",
        "subject": "ریاضی",
        "source_file": "riazi(3)-1404.pdf",
        "pdf_filename": "math/riazi(3)-1404.pdf",
        "chunk_id_prefix": "ri3",
        "printed_offset": 8,                    # verified from page-number footers
        "chapters": [
            {"chapter": "1", "title": "تابع", "page_start": 1, "page_end": 30},
            {"chapter": "2", "title": "مثلثات", "page_start": 31, "page_end": 48},
            {"chapter": "3", "title": "حد بی‌نهایت و حد در بی‌نهایت", "page_start": 49, "page_end": 64},
            {"chapter": "4", "title": "مشتق", "page_start": 65, "page_end": 100},
            {"chapter": "5", "title": "کاربرد مشتق", "page_start": 101, "page_end": 120},
            {"chapter": "6", "title": "هندسه", "page_start": 121, "page_end": 142},
            {"chapter": "7", "title": "احتمال", "page_start": 143, "page_end": 999},
        ],
    },
]

_BOOK_KEYS = ("book_id", "book", "grade", "grade_label", "subject", "source_file")


def _stamp_authority(b):
    """Fill source-authority metadata so every chunk can be traced to its source.

    All books currently in BOOKS_META are original official textbooks, so they get
    the official defaults. A future supplementary / teacher-help (komakdars) book
    would OVERRIDE these in its own BOOKS_META entry, e.g.
    ``"source_kind": "supplementary", "is_official": False, "authority_rank": 40``.
    """
    b.setdefault("source_kind", "official_textbook")
    b.setdefault("authority_rank", 100)
    b.setdefault("is_official", True)
    b.setdefault("canonical_book_id", b.get("book_id", ""))
    return b


def book_pdf_path(book_meta):
    """Absolute path to a book's PDF inside ai/books/. Tries pdf_filename, then the
    basename of source_file. Returns the best candidate even if missing (callers
    check existence and report honestly)."""
    for name in (book_meta.get("pdf_filename"),
                 _os.path.basename(book_meta.get("source_file") or "")):
        if name:
            p = _os.path.join(BOOKS_DIR, name)
            if _os.path.exists(p):
                return p
    # fall back to the first candidate (so the error message is meaningful)
    name = book_meta.get("pdf_filename") or _os.path.basename(
        book_meta.get("source_file") or "book.pdf")
    return _os.path.join(BOOKS_DIR, name)


def get_books_meta():
    """All configured books. Backward-compatible: if BOOKS_META is absent/empty,
    wrap the single BOOK_META so single-book setups keep working unchanged.

    Reads the live ``ai.config.BOOKS_META`` attribute (not this module's local) so
    that overriding the registry at runtime -- e.g. ``ai.config.BOOKS_META = []`` to
    simulate a single-book setup -- is honoured."""
    import ai.config as _cfg
    books = getattr(_cfg, "BOOKS_META", None)
    if not books:
        return [_stamp_authority(dict(BOOK_META))]
    return [_stamp_authority(dict(b)) for b in books]


def get_book_meta(book_id=None, book=None, grade=None):
    """Find a book by book_id, display name, or grade (first match wins).
    Falls back to the primary BOOK_META when nothing matches/was requested."""
    books = get_books_meta()
    for b in books:
        if book_id is not None and b.get("book_id") == book_id:
            return b
    for b in books:
        if book is not None and b.get("book") == book:
            return b
    for b in books:
        if grade is not None and str(b.get("grade")) == str(grade):
            return b
    # default: the configured primary book if present, else first
    for b in books:
        if b.get("book_id") == BOOK_META.get("book_id"):
            return b
    return books[0] if books else dict(BOOK_META)


def get_available_subjects():
    """Distinct subjects across configured books (order-preserving)."""
    seen, out = set(), []
    for b in get_books_meta():
        s = b.get("subject")
        if s and s not in seen:
            seen.add(s); out.append(s)
    return out
