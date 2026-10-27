#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tie each final exam question to the textbook: chapter, page refs, and the
book text its explanation is allowed to use.

The official correction guide cites pages itself («ص ۴۰»), so those win; RAG
search is only the fallback for an answer with no citation. Printed page N
lives at PDF page N + printed_offset — chunks are keyed by the PDF page."""
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Optional

from ai.config.books import get_books_meta
from ai.config.subjects import get_subject_record


# Language subjects: AI explanations added little and repeated extraction errors.
NO_EXPLANATION_SUBJECTS = frozenset({"farsi", "arabic", "english"})


@dataclass
class Enrichment:
    chapter: Optional[int]
    textbook_refs: list
    explanation_md: Optional[str]
    warnings: list = field(default_factory=list)


def book_for(subject_en: str, grade: int) -> Optional[dict]:
    record = get_subject_record(subject_en)
    if record is None:
        return None
    for book in get_books_meta():
        if (book.get("subject") == record["subject"] and str(book.get("grade")) == str(grade)
                and book.get("is_official", True)):
            return book
    return None


def collection_for(subject_en: str) -> Optional[str]:
    record = get_subject_record(subject_en)
    return record["collection"] if record else None


def _chunks_on_pages(store, book: dict, printed_pages: list[int]) -> list[dict]:
    offset = book.get("printed_offset")
    if offset is None:
        return []
    out = []
    for page in printed_pages:
        out += store.get_payloads(where={"$and": [{"book_id": book["book_id"]},
                                                  {"page_start": page + offset}]})
    return out


def _search(store, book: dict, query: str, collection: Optional[str]) -> list[dict]:
    from ai.rag.retrieve import retrieve_multi
    hits = retrieve_multi([query], store, query, k=5, where={"book_id": book["book_id"]},
                          collection=collection)
    return [h["payload"] for h in hits]


def _chapter_of(chunks: list[dict]) -> Optional[int]:
    chapters = [int(c["chapter"]) for c in chunks if str(c.get("chapter", "")).isdigit()]
    return Counter(chapters).most_common(1)[0][0] if chapters else None


def chapter_for_page(book: Optional[dict], printed_page) -> Optional[int]:
    """The chapter a printed page falls in, from the book's own فهرست. For books
    whose chunks were embedded before their chapter table existed: those chunks
    all say «unknown», so the chunk vote finds nothing."""
    if not book or not isinstance(printed_page, int):
        return None
    for ch in book.get("chapters") or []:
        lo, hi = ch.get("page_start"), ch.get("page_end")
        if (str(ch.get("chapter", "")).isdigit() and isinstance(lo, int) and isinstance(hi, int)
                and lo <= printed_page <= hi):
            return int(ch["chapter"])
    return None


def _page_vote(book: Optional[dict], pages) -> Optional[int]:
    found = [c for c in (chapter_for_page(book, p) for p in pages) if c is not None]
    return Counter(found).most_common(1)[0][0] if found else None


def enrich(q, *, subject: str, grade: int, store, explain: Callable,
           book: Optional[dict] = None) -> Enrichment:
    book = book or book_for(subject, grade)
    if book is None:
        return Enrichment(None, [], None, [
            f"سؤال {q.label}: کتاب این درس در corpus نیست؛ ارجاع و توضیح ساخته نشد."])
    warnings = []
    failed = False                  # a specific failure warning already explains the gap
    offset = book.get("printed_offset")
    if q.book_pages:
        pages = list(q.book_pages)
        try:
            chunks = _chunks_on_pages(store, book, pages)
            if not chunks:
                warnings.append(f"سؤال {q.label}: صفحه‌های {pages} در corpus پیدا نشد.")
        except Exception as exc:   # embedding gateway / Chroma down: keep the cited pages
            chunks, failed = [], True
            warnings.append(f"سؤال {q.label}: جستجو در کتاب شکست خورد ({exc}).")
    else:
        try:
            chunks = _search(store, book, q.body_md, collection_for(subject))
        except Exception as exc:
            chunks, failed = [], True
            warnings.append(f"سؤال {q.label}: جستجو در کتاب شکست خورد ({exc}).")
        pages = []
        if chunks:
            if offset is None:
                warnings.append(f"سؤال {q.label}: شمارهٔ صفحهٔ چاپی این کتاب معلوم نیست؛ "
                                f"ارجاع صفحه ساخته نشد.")
            else:
                pages = sorted({int(c["page_start"]) - offset for c in chunks
                                if c.get("page_start") and int(c["page_start"]) - offset > 0})
    chapter = _chapter_of(chunks) or _page_vote(book, pages)
    by_page: dict = {}              # printed page -> the chunks printed on it
    for c in chunks:
        if offset is not None and c.get("page_start"):
            by_page.setdefault(int(c["page_start"]) - offset, []).append(c)
    refs = [{"book": book["book"], "grade": int(book["grade"]),
             "chapter": _chapter_of(by_page.get(p, [])) or chapter_for_page(book, p), "page": p}
            for p in pages]
    explanation = None
    if subject in NO_EXPLANATION_SUBJECTS:
        warnings.append(f"سؤال {q.label}: برای درس‌های زبان توضیح AI ساخته نمی‌شود.")
        return Enrichment(chapter, refs, None, warnings)
    if chunks and q.answer_md:
        try:
            explanation = explain(q, chunks)
        except Exception as exc:   # gateway down, cut-off answer: the draft still lands
            failed = True
            warnings.append(f"سؤال {q.label}: ساخت توضیح شکست خورد ({exc}).")
    if explanation is None and not failed:
        warnings.append(f"سؤال {q.label}: توضیح ساخته نشد (متن کتاب یا پاسخ رسمی نبود).")
    return Enrichment(chapter, refs, explanation, warnings)
