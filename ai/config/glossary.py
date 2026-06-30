#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Glossary loading and the chunk-derived fallback book index.

Page ranges, section titles and keywords are derived ONLY from real config or
real chunk content -- nothing is invented.
"""
import os as _os
import json as _json
import glob as _glob

from .paths import OUTPUT_DIR as _OUTPUT_DIR
from .books import get_books_meta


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
