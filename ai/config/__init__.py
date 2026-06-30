#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Book-level configuration and shared constants for the extraction pipeline."""

BOOK_META = {
    "book_id": "shimi_12",
    "book": "شیمی ۳",
    "grade": "12",
    "grade_label": "دوازدهم",
    "subject": "شیمی",
    "source_file": "davazdahom-reshte-olomtajrobi-shimi(3)-1404.pdf",
}

# Chapter boundaries by *printed* page; mapped printed->pdf index at runtime.
# This is the primary/default book's chapter list (kept for the extraction pipeline,
# which is single-book per run). Multi-book structure lives in BOOKS_META below.
CHAPTERS = [
    (1, "مولکول‌ها در خدمت تندرستی", 1, 36),
    (2, "آسایش و رفاه در سایه شیمی", 37, 66),
    (3, "شیمی، جلوه‌ای از هنر، زیبایی و ماندگاری", 67, 90),
    (4, "شیمی، راهی به سوی آینده‌ای روشن‌تر", 91, 123),
]

# main reading column hugs the right margin (Persian/Arabic); False for LTR books
RTL_MAIN_ON_RIGHT = True

# Educational callout headings -> block type. Order matters (specific first).
CALLOUT_HEADINGS = [
    ("آیا می دانید", "did_you_know"),
    ("آیا میدانید", "did_you_know"),
    ("خود را بیازمایید", "self_test"),
    ("با هم بیندیشیم", "lets_think"),
    ("فکر کنید", "lets_think"),
    ("فعالیت", "activity"),
    ("کاوش کنید", "activity"),
    ("در میان تجربه", "activity"),
    ("تمرین", "exercise"),
    ("مثال", "example"),
    ("پاسخ", "example"),
]

# chunk size guidance (characters)
TARGET_MIN, TARGET_MAX, HARD_MAX = 500, 1200, 1800

# types kept whole (never split, atomic educational units)
SMALL_TYPES = {"equation", "table", "figure_caption", "did_you_know", "self_test",
               "lets_think", "activity", "exercise", "sidebar", "example"}

# ===========================================================================
# Multi-book registry
# ===========================================================================
# The knowledge base can hold several chemistry books across grades. Only books
# that physically exist are listed here. Chapter/page detail is included ONLY
# where it has been verified (the extracted book); for not-yet-extracted books we
# leave chapters=[] so the system never invents structure it cannot back up.
#
# `grade` keeps the numeric convention already stamped into the indexed chunks
# ("10"/"11"/"12") so retrieval filters keep matching; `grade_label` is the
# human-readable Persian ordinal for display.
#
# Per-book extraction fields:
#   pdf_filename     : the actual file inside ai/books/ (extraction reads this)
#   chunk_id_prefix  : keeps chunk ids unique + traceable across books
#   printed_offset   : pdf_page - printed_page; only set when verified, else None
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

import os as _os
import json as _json
import glob as _glob

_AI_DIR = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_OUTPUT_DIR = _os.path.join(_AI_DIR, "output")
BOOKS_DIR = _os.path.join(_AI_DIR, "books")

_BOOK_KEYS = ("book_id", "book", "grade", "grade_label", "subject", "source_file")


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
    wrap the single BOOK_META so single-book setups keep working unchanged."""
    books = globals().get("BOOKS_META")
    if not books:
        return [dict(BOOK_META)]
    return [dict(b) for b in books]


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


# ===========================================================================
# Subjects <-> collections registry (label map for the retrieval router)
# ===========================================================================
# Known subject label mapping. A subject is only *available* for retrieval when it
# actually has at least one configured book (see get_available_collections). Listing
# a subject here is NOT inventing books -- it only lets the router resolve a user's
# subject token and answer "unsupported" intelligently for subjects with no books yet.
SUBJECTS = [
    {"subject": "شیمی",       "subject_en": "chemistry", "collection": "chemistry_books"},
    {"subject": "فیزیک",      "subject_en": "physics",   "collection": "physics_books"},
    {"subject": "ریاضی",      "subject_en": "math",      "collection": "math_books"},
    {"subject": "عربی",       "subject_en": "arabic",    "collection": "arabic_books"},
    {"subject": "زیست‌شناسی", "subject_en": "biology",   "collection": "biology_books"},
]


def get_subject_record(token):
    """Resolve any subject token (Persian name, english id, or collection) to its
    registry record. Returns None if unknown. Does not check availability."""
    if not token:
        return None
    t = str(token).strip().lower()
    for s in SUBJECTS:
        if t in (s["subject"].lower(), s["subject_en"].lower(), s["collection"].lower()):
            return dict(s)
    for s in SUBJECTS:                       # loose contains-match (e.g. "شیمی دهم")
        if s["subject"] in str(token) or s["subject_en"].lower() in t:
            return dict(s)
    return None


def get_collection_for_subject(subject):
    rec = get_subject_record(subject)
    return rec["collection"] if rec else None


def get_available_collections():
    """Collections that actually have books (availability-gated)."""
    present = set(get_available_subjects())
    return [s["collection"] for s in SUBJECTS if s["subject"] in present]


# ---- glossary (multi-book aware) ------------------------------------------
def _glossary_files():
    """All glossary files in output/: glossary.json + glossary_<book_id>.json."""
    files = []
    base = _os.path.join(_OUTPUT_DIR, "glossary.json")
    if _os.path.exists(base):
        files.append(base)
    files.extend(sorted(_glob.glob(_os.path.join(_OUTPUT_DIR, "glossary_*.json"))))
    return files


def _load_glossary_entries():
    """Raw glossary entries [{fa, en, page, ...}] merged across all glossary files."""
    out = []
    for path in _glossary_files():
        try:
            data = _json.load(open(path, encoding="utf-8"))
            if isinstance(data, list):
                out.extend(data)
        except Exception:
            continue
    return out


def get_glossary_terms():
    """Distinct Persian glossary terms across all configured books (no invention)."""
    seen, out = set(), []
    for g in _load_glossary_entries():
        fa = (g or {}).get("fa")
        if fa and fa not in seen:
            seen.add(fa); out.append(fa)
    return out


# ---- chunk-derived fallback index -----------------------------------------
_CHUNKS_CACHE = None


def _load_chunks(path=None):
    """Load chunks_clean.jsonl once (cached). Returns [] if the file is absent.

    This is the FALLBACK source for book_index when config lacks chapter detail,
    and the way we know which books actually have indexed content.
    """
    global _CHUNKS_CACHE
    if _CHUNKS_CACHE is not None and path is None:
        return _CHUNKS_CACHE
    p = path or _os.path.join(_OUTPUT_DIR, "chunks_clean.jsonl")
    rows = []
    if _os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(_json.loads(line))
                except Exception:
                    continue
    if path is None:
        _CHUNKS_CACHE = rows
    return rows


def _chunk_index_groups(chunks, glossary_terms):
    """Group chunks by (book, grade, subject, chapter) -> compact index entries.
    page ranges and keywords are derived ONLY from real chunk content."""
    groups = {}
    for c in chunks:
        key = (c.get("book"), str(c.get("grade")), c.get("subject"), str(c.get("chapter")))
        g = groups.setdefault(key, {"pages": [], "titles": [], "text": [], "count": 0})
        g["count"] += 1
        for pk in ("page_start", "page_end"):
            v = c.get(pk)
            if isinstance(v, int):
                g["pages"].append(v)
        st = c.get("section_title")
        if st and st not in g["titles"]:
            g["titles"].append(st)
        nt = c.get("normalized_text") or c.get("text") or ""
        if nt:
            g["text"].append(nt)
    entries = []
    for (book, grade, subject, chapter), g in groups.items():
        blob = "\n".join(g["text"])
        keywords = [t for t in glossary_terms if t and t in blob][:8]
        entries.append({
            "book": book,
            "grade": grade,
            "subject": subject,
            "chapter": chapter,
            "section_title": g["titles"][0] if g["titles"] else None,
            "page_start": min(g["pages"]) if g["pages"] else None,
            "page_end": max(g["pages"]) if g["pages"] else None,
            "keywords": keywords,
            "chunk_count": g["count"],
        })
    return entries


def get_book_index(focus_book=None, focus_grade=None, query="", max_entries=80):
    """Flat, compact, multi-book index for LLM context.

    Primary source: configured BOOKS_META chapters.
    Fallback/augment: metadata grouped from existing chunks (chunks_clean.jsonl).
    Entries are real only -- page ranges/section titles/keywords come from config
    or actual chunk content; nothing is invented. `indexed` flags whether the book
    currently has retrievable chunks, so callers can reason about data availability.
    """
    glossary_terms = get_glossary_terms()
    chunks = _load_chunks()
    chunk_entries = _chunk_index_groups(chunks, glossary_terms) if chunks else []

    # which (book, chapter) pairs the chunks can enrich
    by_book_chapter = {}
    indexed_books = set()
    for e in chunk_entries:
        indexed_books.add(e["book"])
        by_book_chapter[(e["book"], str(e["chapter"]))] = e

    entries = []
    for b in get_books_meta():
        book, grade, subject = b.get("book"), str(b.get("grade")), b.get("subject")
        indexed = book in indexed_books
        chapters = b.get("chapters") or []
        if chapters:
            for ch in chapters:
                cnum = str(ch.get("chapter"))
                enrich = by_book_chapter.get((book, cnum), {})
                entries.append({
                    "book_id": b.get("book_id"),
                    "book": book, "subject": subject, "grade": grade,
                    "chapter": ch.get("title") or cnum,
                    "chapter_number": cnum,
                    "section_title": enrich.get("section_title"),
                    "page_start": ch.get("page_start") if ch.get("page_start") is not None
                                  else enrich.get("page_start"),
                    "page_end": ch.get("page_end") if ch.get("page_end") is not None
                                else enrich.get("page_end"),
                    "keywords": enrich.get("keywords", []),
                    "indexed": indexed,
                })
        else:
            # no config chapters: fall back to chunk-derived chapter groups (if any)
            book_chunk_entries = [e for e in chunk_entries if e["book"] == book]
            if book_chunk_entries:
                for e in book_chunk_entries:
                    entries.append({
                        "book_id": b.get("book_id"),
                        "book": book, "subject": subject, "grade": grade,
                        "chapter": e.get("chapter"),
                        "chapter_number": e.get("chapter"),
                        "section_title": e.get("section_title"),
                        "page_start": e.get("page_start"),
                        "page_end": e.get("page_end"),
                        "keywords": e.get("keywords", []),
                        "indexed": True,
                    })
            else:
                # book exists but has no indexed content yet -> honest book-level stub
                entries.append({
                    "book_id": b.get("book_id"),
                    "book": book, "subject": subject, "grade": grade,
                    "chapter": None, "chapter_number": None, "section_title": None,
                    "page_start": None, "page_end": None, "keywords": [],
                    "indexed": False,
                })

    # rank: focus book/grade first, then query-keyword matches, then the rest
    q = (query or "").strip()

    def rank(e):
        score = 0
        if focus_book and e["book"] == focus_book:
            score -= 100
        if focus_grade and str(e["grade"]) == str(focus_grade):
            score -= 50
        if e.get("indexed"):
            score -= 5
        if q:
            hay = " ".join(filter(None, [e.get("chapter"), e.get("section_title"),
                                         " ".join(e.get("keywords", []))]))
            if any(tok and tok in hay for tok in q.split()):
                score -= 20
        return score

    entries.sort(key=rank)
    return entries[:max_entries]
