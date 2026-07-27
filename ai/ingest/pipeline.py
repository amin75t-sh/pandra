#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Facade for the textbook extraction pipeline.

The implementation now lives in one folder (package) per module:
  config/        book metadata + shared constants
  persian_text/  normalization + RTL line repair
  equations/     chemical equation detection + repair
  layout/        words -> lines -> columns -> ordered blocks -> rendered text
  classify/      block -> educational content type
  hard_pages/    vision-queue detection
  chunking/      educational chunking + metadata record building
  qa/            chunk validation / QA report
  io_utils/      jsonl writer

This module just re-exports them so existing imports keep working
(e.g. `import textbook_pipeline as TB; TB.detect_columns(...)`).
"""
from ai.config import (BOOK_META, BOOKS_META, CHAPTERS, RTL_MAIN_ON_RIGHT,
                    CALLOUT_HEADINGS, TARGET_MIN, TARGET_MAX, HARD_MAX, SMALL_TYPES,
                    BOOKS_DIR, get_books_meta, get_book_meta, get_available_subjects,
                    get_book_index, get_glossary_terms, book_pdf_path)
from ai.common.persian_text import normalize_persian_text, fix_rtl_line, fix_rtl_units
from ai.ingest.equations import (detect_equation_lines, is_formula_dense,
                       repair_chemical_equation)
from ai.ingest.layout import (Block, extract_words_with_bboxes, group_words_into_lines,
                    detect_columns, order_blocks_rtl, render_block, line_units)
from ai.ingest.classify import classify_block_type
from ai.ingest.hard_pages import detect_hard_pages
from ai.ingest.chunking import build_record, create_educational_chunks
from ai.ingest.math_layout import (reconstruct_math, reconstruct_region,
                            is_meaningful_math, is_clean_math)
from ai.ingest.qa import validate_chunks
from ai.common.io import write_jsonl

__all__ = [
    "BOOK_META", "BOOKS_META", "CHAPTERS", "RTL_MAIN_ON_RIGHT", "CALLOUT_HEADINGS",
    "TARGET_MIN", "TARGET_MAX", "HARD_MAX", "SMALL_TYPES",
    "BOOKS_DIR", "get_books_meta", "get_book_meta", "get_available_subjects",
    "get_book_index", "get_glossary_terms", "book_pdf_path",
    "normalize_persian_text", "fix_rtl_line", "fix_rtl_units",
    "detect_equation_lines", "is_formula_dense", "repair_chemical_equation",
    "Block", "extract_words_with_bboxes", "group_words_into_lines",
    "detect_columns", "order_blocks_rtl", "render_block", "line_units",
    "classify_block_type", "detect_hard_pages",
    "build_record", "create_educational_chunks",
    "reconstruct_math", "reconstruct_region", "is_meaningful_math", "is_clean_math",
    "validate_chunks", "write_jsonl",
]
