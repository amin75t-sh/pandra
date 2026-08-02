#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the read-only book catalog: /api/catalog.

Chapters without verified structure are omitted rather than invented — see
`ai/config/books.py`'s "no invention" rule."""
from fastapi import APIRouter, Depends

from backend.app.api.routes.auth import get_current_user
from backend.app.api.routes.adaptive_learning import require_adaptive_learning_enabled
from backend.app.schemas.catalog import CatalogBook, CatalogChapter, CatalogResponse
from ai.config.books import get_books_meta

# Exists only to serve the adaptive-learning wizard's book/chapter picker, so
# it's gated behind the same feature flag as the rest of that module.
router = APIRouter(prefix="/api/catalog", tags=["catalog"],
                   dependencies=[Depends(get_current_user), Depends(require_adaptive_learning_enabled)])


@router.get("/books", response_model=CatalogResponse)
def list_catalog_books():
    books = [
        CatalogBook(
            book_id=b["book_id"], book=b["book"], subject=b["subject"],
            grade=str(b["grade"]), grade_label=b["grade_label"],
            chapters=[CatalogChapter(chapter_id=c["chapter"], title=c["title"])
                     for c in b.get("chapters") or []],
        )
        for b in get_books_meta()
    ]
    return CatalogResponse(books=books)
