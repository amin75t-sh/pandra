#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only book/chapter catalog — lets the adaptive-learning wizard offer
valid book -> chapter choices instead of free text. Sourced from
`ai.config.books.get_books_meta()`, the single place that registry lives."""
from typing import Optional

from pydantic import BaseModel


class CatalogChapter(BaseModel):
    chapter_id: str
    title: str


class CatalogBook(BaseModel):
    book_id: str
    book: str
    subject: str
    grade: str
    grade_label: str
    # Two books can share a title (the official textbook and a کمک‌درسی guide
    # both read "فارسی ۲"); the publisher is what tells them apart in the UI.
    publisher: Optional[str] = None
    is_official: bool = True
    chapters: list[CatalogChapter]


class CatalogResponse(BaseModel):
    books: list[CatalogBook]
