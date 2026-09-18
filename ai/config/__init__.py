#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Book-level configuration and shared constants for the extraction pipeline.

The implementation is split across focused submodules; this module re-exports the
public surface so existing ``from ai.config import X`` and ``import ai.config as C``
call sites keep working unchanged.

  constants.py  static constants (BOOK_META, CHAPTERS, chunk sizing, callouts)
  paths.py      filesystem anchors (BOOKS_DIR, OUTPUT_DIR)
  books.py      multi-book registry + book lookup helpers
  subjects.py   subject <-> collection registry for the retrieval router
  glossary.py   glossary loading + chunk-derived fallback book index
  prompts.py    loads prompts.yaml, the single source for every system prompt
"""
from .constants import (
    BOOK_META, CHAPTERS, RTL_MAIN_ON_RIGHT, CALLOUT_HEADINGS,
    TARGET_MIN, TARGET_MAX, HARD_MAX, SMALL_TYPES,
)
from .paths import BOOKS_DIR, OUTPUT_DIR
from .books import (
    BOOKS_META, book_pdf_path, get_books_meta, get_book_meta, get_available_subjects,
)
from .subjects import (
    SUBJECTS, get_subject_record, get_collection_for_subject, get_available_collections,
)
from .glossary import get_glossary_terms, get_book_index
from .prompts import get_prompt, render_prompt

__all__ = [
    "BOOK_META", "CHAPTERS", "RTL_MAIN_ON_RIGHT", "CALLOUT_HEADINGS",
    "TARGET_MIN", "TARGET_MAX", "HARD_MAX", "SMALL_TYPES",
    "BOOKS_DIR", "OUTPUT_DIR",
    "BOOKS_META", "book_pdf_path", "get_books_meta", "get_book_meta",
    "get_available_subjects",
    "SUBJECTS", "get_subject_record", "get_collection_for_subject",
    "get_available_collections",
    "get_glossary_terms", "get_book_index",
    "get_prompt", "render_prompt",
]
