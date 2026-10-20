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


def test_a_refused_proposal_is_never_applied():
    v = _verdict(_proposals(refused=["similarity 0.62"]), {"q1": {"body_md": "حننداقل انننرژی"}})
    assert v == ["refused: similarity 0.62"]


def test_text_edited_since_the_scan_is_not_overwritten():
    v = _verdict(_proposals(), {"q1": {"body_md": "حداقل انرژی (اصلاح دستی)"}})
    assert v == ["changed since the scan"]


def test_a_deleted_question_is_reported():
    assert _verdict(_proposals(), {}) == ["question gone"]


def test_unknown_fields_are_ignored():
    props = {"e": {"fields": {"q1": {"max_score": {"old": "1", "new": "20", "refused": []}}}}}
    assert ax.plan(props, {"q1": {}}) == []


def test_a_proposal_from_the_old_prompt_is_never_applied():
    v = _verdict(_proposals(prompt_version=1), {"q1": {"body_md": "حننداقل انننرژی"}})
    assert v == ["refused: made by an old prompt"]
