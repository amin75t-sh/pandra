#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the read-only book catalog: /api/catalog.

Chapters without verified structure are omitted rather than invented — see
`ai/config/books.py`'s "no invention" rule.

Not gated behind ADAPTIVE_LEARNING_ENABLED: this is just book metadata (no
adaptive-learning state, no PII), and RoadmapPage's only creation entry point
is the wizard that calls this on load — gating it would strand that page
with an unrecoverable load error whenever the feature flag is off."""
from fastapi import APIRouter, Depends

from backend.app.api.routes.auth import get_current_user
from backend.app.schemas.catalog import CatalogBook, CatalogChapter, CatalogResponse
from backend.app.services.primary.access import primary_grade_of
from backend.app.services.primary.learning import PrimaryLearning
from ai.config.books import get_books_meta

router = APIRouter(prefix="/api/catalog", tags=["catalog"],
                   dependencies=[Depends(get_current_user)])


@router.get("/books", response_model=CatalogResponse)
def list_catalog_books(user=Depends(get_current_user)):
    """Only books with verified chapter structure.

    The wizard requires a chapter before a session can be created, so a book
    with no chapters is a dead end: the learner picks it, the chapter select
    stays empty, and both submit buttons stay disabled with no way forward.
    Offering only what can be completed is the honest listing — a book joins it
    as soon as its chapters are extracted into `ai/config/books.py`."""
    if primary_grade_of(user) is not None:
        # Primary learners only ever see ready books of their own grade, and
        # nothing at all while primary learning is switched off.
        primary_books = PrimaryLearning(user=user).catalog_books()
        return CatalogResponse(books=[CatalogBook(**b) for b in primary_books])
    books = [
        CatalogBook(
            book_id=b["book_id"], book=b["book"], subject=b["subject"],
            grade=str(b["grade"]), grade_label=b["grade_label"],
            publisher=b.get("publisher"), is_official=bool(b.get("is_official", True)),
            chapters=[CatalogChapter(chapter_id=c["chapter"], title=c["title"])
                     for c in b["chapters"]],
        )
        for b in get_books_meta()
        if b.get("chapters")
    ]
    return CatalogResponse(books=books)
