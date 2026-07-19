"""File-only reader for the textbook corpus produced by `ai/`.

We deliberately read ``ai/output/chunks_clean.jsonl`` and ``glossary.json`` as
**plain files** (no imports from the ``ai`` package — that code stays untouched).
This gives the stubbed AI features a real, grounded source: book/chapter
metadata + retrievable chunk text + a glossary, so generated roadmaps, lessons,
and chat replies reference actual textbook content instead of inventing it.

Loaded once into memory on first use (~1300 chunks, a few MB) and cached.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable

# Resolve relative to the repo root (parent of this package's parent).
_HERE = os.path.dirname(__file__)
_REPO_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
_OUTPUT = os.path.join(_REPO_ROOT, "ai", "output")
_CHUNKS_PATH = os.path.join(_OUTPUT, "chunks_clean.jsonl")
_GLOSSARY_PATH = os.path.join(_OUTPUT, "glossary.json")


@dataclass
class Chunk:
    id: str
    book_id: str
    book: str
    grade: str
    subject: str
    chapter: str
    chapter_title: str
    section_title: str
    page_start: int | None
    page_end: int | None
    type: str
    text: str

    @classmethod
    def from_record(cls, r: dict) -> "Chunk":
        return cls(
            id=str(r.get("id") or r.get("book_id", "") + ":" + str(r.get("page_start") or "")),
            book_id=str(r.get("book_id") or ""),
            book=str(r.get("book") or ""),
            grade=str(r.get("grade") or ""),
            subject=str(r.get("subject") or ""),
            chapter=str(r.get("chapter") or ""),
            chapter_title=str(r.get("chapter_title") or ""),
            section_title=str(r.get("section_title") or ""),
            page_start=r.get("page_start"),
            page_end=r.get("page_end"),
            type=str(r.get("type") or "main_text"),
            text=str(r.get("normalized_text") or r.get("text") or ""),
        )

    @property
    def cite(self) -> str:
        page = self.page_start if self.page_start is not None else "—"
        return f"{self.book}، صفحهٔ {page}"


@dataclass
class Corpus:
    chunks: list[Chunk] = field(default_factory=list)
    books: dict[str, dict] = field(default_factory=dict)  # book_id -> {book,grade,subject,chapters:set}

    @property
    def available(self) -> bool:
        return bool(self.chunks)


def _load_corpus() -> Corpus:
    corpus = Corpus()
    if not os.path.exists(_CHUNKS_PATH):
        # Corpus not present (e.g. fresh checkout without the ai/ artifacts).
        # The stubs degrade gracefully to generic Persian content.
        return corpus
    with open(_CHUNKS_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            ch = Chunk.from_record(rec)
            if not ch.text.strip():
                continue
            corpus.chunks.append(ch)
            meta = corpus.books.setdefault(
                ch.book_id,
                {"book": ch.book, "grade": ch.grade, "subject": ch.subject, "chapters": set()},
            )
            if ch.chapter_title:
                meta["chapters"].add(ch.chapter_title)
    return corpus


@lru_cache(maxsize=1)
def get_corpus() -> Corpus:
    return _load_corpus()


@lru_cache(maxsize=1)
def glossary_terms() -> tuple[str, ...]:
    if not os.path.exists(_GLOSSARY_PATH):
        return ()
    try:
        data = json.load(open(_GLOSSARY_PATH, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    return tuple(d.get("fa", "") for d in data if isinstance(d, dict) and d.get("fa"))


def _score_chunk(chunk: Chunk, terms: Iterable[str]) -> int:
    """Cheap overlap score: count of distinct query terms appearing in text."""
    text = chunk.text
    return sum(1 for t in terms if t and t in text)


def search(query: str, k: int = 5, subject: str | None = None) -> list[Chunk]:
    """Token-overlap retrieval over the corpus. Returns the top-k chunks.

    Not a semantic search — just enough grounding for stubs to cite real
    textbook passages by keyword. The real RAG stack lives in ``ai/``; this is
    a stand-in that requires no model services.
    """
    corpus = get_corpus()
    if not corpus.chunks:
        return []
    # Split on whitespace + keep tokens >= 2 chars; drop Persian stop-words.
    stop = {"در", "از", "که", "را", "با", "و", "به", "برای", "است", "این", "آن", "چه", "کدام"}
    terms = [t for t in (query or "").split() if len(t) >= 2 and t not in stop]
    if not terms:
        return []
    pool = corpus.chunks
    if subject:
        pool = [c for c in pool if c.subject == subject]
    scored = sorted(((_score_chunk(c, terms), c) for c in pool), key=lambda x: x[0], reverse=True)
    return [c for score, c in scored if score > 0][:k]
