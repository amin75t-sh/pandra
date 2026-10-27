#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hand-verified corrections land only on the text they were made against."""
from backend.scripts import apply_final_exam_corrections as ap

C = {
    "q1": {"fields": {"body_md": {"old": "سواالت باال", "new": "سؤالات بالا"},
                      "official_answer_md": {"old": "ارمجندی", "new": "ارجمندی"}}},
    "q2": {"fields": {"body_md": {"old": "خاانواده", "new": "خانواده"}}},
}


def test_a_field_is_written_only_over_its_old_text():
    current = {"q1": {"body_md": "سواالت باال", "official_answer_md": "ارجمندی"},
               "q2": {"body_md": "خانوادهٔ ویرایش‌شده", "official_answer_md": ""}}
    got = {(q, f): v for q, f, v in ap.plan(C, current)}
    assert got[("q1", "body_md")] == "apply"
    assert got[("q1", "official_answer_md")] == "done"
    assert got[("q2", "body_md")] == "changed since"     # a staff edit wins


def test_only_fully_corrected_questions_are_unhidden():
    current = {"q1": {"body_md": "سواالت باال", "official_answer_md": "ارمجندی"},
               "q2": {"body_md": "دیگر", "official_answer_md": ""}}
    assert ap.unhideable(C, ap.plan(C, current)) == {"q1"}


def test_a_missing_question_is_reported():
    assert ap.plan(C, {})[0][2] == "question gone"
