#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Applying proofread question texts: only clean proposals, only on untouched text."""
from backend.scripts import apply_final_exam_text_fixes as ax


def _proposals(**field):
    p = {"label": "15", "old": "حننداقل انننرژی", "new": "حداقل انرژی", "refused": [], "prompt_version": 2}
    p.update(field)
    return {"exam-1": {"title": "فیزیک ۳ دی ۱۴۰۱", "fields": {"q1": {"body_md": p}}}}


def _verdict(proposals, current):
    return [c[-1] for c in ax.plan(proposals, current)]


def test_a_clean_proposal_on_untouched_text_is_applied():
    assert _verdict(_proposals(), {"q1": {"body_md": "حننداقل انننرژی"}}) == ["apply"]


def test_a_word_swap_is_refused_even_if_the_file_says_clean():
    v = _verdict(_proposals(old="رر باار", new="هر عبارت", refused=[]), {"q1": {"body_md": "رر باار"}})
    assert v[0].startswith("refused: unverified")


def test_a_spelling_question_is_refused_even_if_the_file_says_clean():
    old = "املای یک واژه نادرست است: احتزاز"
    v = _verdict(_proposals(old=old, new="املای یک واژه نادرست است: اهتزاز"), {"q1": {"body_md": old}})
    assert "spelling question" in v[0]


def test_text_edited_since_the_scan_is_not_overwritten():
    v = _verdict(_proposals(), {"q1": {"body_md": "حداقل انرژی (اصلاح دستی)"}})
    assert v == ["changed since the scan"]


def test_a_deleted_question_is_reported():
    assert _verdict(_proposals(), {}) == ["question gone"]


def test_unknown_fields_are_ignored():
    props = {"e": {"fields": {"q1": {"max_score": {"old": "1", "new": "20", "refused": []}}}}}
    assert ax.plan(props, {"q1": {}}) == []
