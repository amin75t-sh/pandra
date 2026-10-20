"""Hiding broken final exam content is planned row by row and reversible."""
from datetime import datetime
from types import SimpleNamespace as NS

from backend.scripts.hide_final_exam_items import plan


def _rows():
    exams = {"e1": NS(status="published", title_fa="فارسی ۲", session_label="تیر ۱۴۰۵"),
             "e2": NS(status="draft", title_fa="دین ۳", session_label="تیر ۱۴۰۵")}
    qs = {"q1": NS(hidden_at=None, label="14"), "q2": NS(hidden_at=datetime(2026, 10, 20), label="3")}
    return exams, qs


def test_hide_unpublishes_exams_and_hides_questions_once():
    exams, qs = _rows()
    out = plan({"exams": ["e1", "e2"], "questions": ["q1", "q2"]}, exams, qs)
    assert [(k, i, c) for k, i, _, c in out] == [("exam", "e1", "published → draft"), ("question", "q1", "hide")]


def test_undo_reverses_only_what_hiding_changed():
    exams, qs = _rows()
    out = plan({"exams": ["e1", "e2"], "questions": ["q1", "q2"]}, exams, qs, undo=True)
    assert [(k, i, c) for k, i, _, c in out] == [("exam", "e2", "draft → published"), ("question", "q2", "unhide")]


def test_unknown_ids_are_reported():
    exams, qs = _rows()
    out = plan({"exams": ["nope"], "questions": ["gone"]}, exams, qs)
    assert [c for *_, c in out] == ["missing", "missing"]
