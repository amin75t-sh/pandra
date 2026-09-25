#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG-004: source-authority metadata on already-embedded chunks.

The two گاج «فرمول بیست» فارسی guides were ingested as `is_official=True` under the
same display names as the ministry books («فارسی ۲», «فارسی ۳»). A citation of
«فارسی ۲، صفحهٔ ۴۵» could therefore point at a page of the guide while the learner
opened the official book. Only metadata changes — nothing is re-extracted or
re-embedded — but it changes in every stored copy of a chunk.
"""
import pytest

from ai.cli.restamp_source import restamp_payload
from ai.config import get_book_meta

GAJ = {"book_id": "adabiat_11", "book": "فارسی ۲ (فرمول بیست، کمک‌درسی)",
       "source_kind": "supplementary", "is_official": False, "authority_rank": 40}


def _chunk(book_id="adabiat_11", book="فارسی ۲", official=True):
    return {"book_id": book_id, "book": book, "source_kind": "supplementary",
            "is_official": official, "authority_rank": 40}


def test_the_guide_is_relabelled_and_demoted():
    p = _chunk()
    assert restamp_payload(p, GAJ) is True
    assert p["is_official"] is False
    assert p["book"] == "فارسی ۲ (فرمول بیست، کمک‌درسی)"


def test_other_books_are_left_alone():
    p = _chunk(book_id="farsi_11")
    assert restamp_payload(p, GAJ) is False
    assert p["is_official"] is True and p["book"] == "فارسی ۲"


def test_second_run_reports_no_change():
    p = _chunk()
    assert restamp_payload(p, GAJ) is True
    assert restamp_payload(p, GAJ) is False


# ---- the catalog itself ----------------------------------------------------
@pytest.mark.parametrize("book_id, official_id", [("adabiat_11", "farsi_11"),
                                                  ("adabiat_12", "farsi_12")])
def test_the_guides_are_supplementary_and_named_apart_from_the_official_book(book_id, official_id):
    guide = get_book_meta(book_id=book_id)
    official = get_book_meta(book_id=official_id)
    assert guide["is_official"] is False
    assert guide["source_kind"] == "supplementary"
    assert guide["book"] != official["book"]
    assert "کمک‌درسی" in guide["book"]


def test_no_supplementary_book_is_marked_official():
    """PRD I-03: `supplementary` cannot publish with is_official=True."""
    from ai.config.books import BOOKS_META
    for b in BOOKS_META:
        if b.get("source_kind") == "supplementary":
            assert b.get("is_official") is False, b["book_id"]


def test_the_invariant_is_enforced_not_just_observed():
    from ai.config.books import _stamp_authority
    with pytest.raises(ValueError):
        _stamp_authority({"book_id": "x", "source_kind": "supplementary",
                          "is_official": True})
