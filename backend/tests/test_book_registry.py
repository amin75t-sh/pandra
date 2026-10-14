#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The book registry stays internally consistent as books are added.

Each rule guards a silent failure: a repeated chunk_id_prefix makes
prepare_embeddings skip the newer book's chunks as "already embedded"; a
repeated display name makes get_book_meta(book=...) (roadmaps) pick the wrong
edition; a subject that does not resolve to its own record lands the book in
the legacy default collection (chemistry_books).
"""
import pytest

from ai.config.books import BOOK_MAJORS, MAJORS, get_books_meta
from ai.config.subjects import SUBJECTS, get_subject_record

BOOKS = get_books_meta()


@pytest.mark.parametrize("key", ["book_id", "chunk_id_prefix", "book", "pdf_filename"])
def test_registry_keys_are_unique(key):
    values = [b[key] for b in BOOKS]
    assert len(values) == len(set(values)), sorted(v for v in values if values.count(v) > 1)


def test_every_book_subject_resolves_to_its_own_record():
    for b in BOOKS:
        rec = get_subject_record(b["subject"])
        assert rec and rec["subject"] == b["subject"], b["book_id"]


def test_subject_collections_are_unique():
    for key in ("subject", "subject_en", "collection"):
        values = [s[key] for s in SUBJECTS]
        assert len(values) == len(set(values)), key


def test_every_book_majors_entry_names_a_real_book_and_major():
    ids = {b["book_id"] for b in BOOKS}
    assert set(BOOK_MAJORS) <= ids
    for b in BOOKS:
        assert b["majors"] and set(b["majors"]) <= set(MAJORS), b["book_id"]


@pytest.mark.parametrize("token, subject", [
    ("ریاضی و آمار دهم", "ریاضی و آمار"),
    ("ریاضیات گسسته", "ریاضیات گسسته"),
    ("ریاضی ۲", "ریاضی"),
    ("تاریخ معاصر ایران", "تاریخ معاصر"),
    ("تاریخ ۲", "تاریخ"),
    ("روانشناسی", "روان‌شناسی"),
    ("روان شناسی", "روان‌شناسی"),
    ("math_statistics", "ریاضی و آمار"),
    ("humanities_history", "تاریخ"),
    ("history", "تاریخ معاصر"),
])
def test_subject_lookup_prefers_the_longest_name(token, subject):
    assert get_subject_record(token)["subject"] == subject
