# backend/tests/test_final_exam_extract.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turning vision readings of exam pages into matched question/answer pairs.
No network: the vision call is injected."""
import pytest
from PIL import Image

import ai.rag.vision as vision
from ai.ingest.final_exam_extract import extract_exam, normalize_label, to_number
from ai.ingest.final_exam_pages import RenderedPage, crop_figure


def _page(index, source="questions"):
    return RenderedPage(index, source, Image.new("RGB", (100, 200), "white"))


def _q(label, body="متن", score=1.0, figures=()):
    return {"label": label, "body_md": body, "max_score": score,
            "figures": [{"bbox": b} for b in figures]}


def _a(label, text="جواب", pages=()):
    return {"label": label, "answer_md": text, "pages": list(pages)}


# ---- Review Focus 1: Persian digits ----------------------------------------
@pytest.mark.parametrize("raw,label", [("۳", "3"), ("3", "3"), (" ۱۲ ", "12"), ("٤-", "4"), ("3)", "3")])
def test_normalize_label(raw, label):
    assert normalize_label(raw) == label


@pytest.mark.parametrize("raw,num", [("۱/۷۵", 1.75), ("1.25", 1.25), (0.75, 0.75), ("۰٫۵", 0.5),
                                     ("", None), (None, None), ("abc", None),
                                     ("nan", None), ("inf", None), ("-inf", None),
                                     (float("nan"), None), (float("inf"), None)])
def test_to_number(raw, num):
    assert to_number(raw) == num


def test_persian_and_latin_labels_still_match():
    readings = {
        0: {"page_kind": "questions", "questions": [_q("۱", score="۱۰"), _q("۲", score="۱۰")], "answers": []},
        1: {"page_kind": "key", "questions": [], "answers": [_a("1", pages=["۴۰"]), _a("2")]},
    }
    pages = [_page(0, "questions"), _page(0, "key")]
    result = extract_exam(pages, lambda p: readings[0 if p.source == "questions" else 1])
    assert [(q.label, q.max_score, q.answer_md, q.book_pages) for q in result.questions] == [
        ("1", 10.0, "جواب", [40]), ("2", 10.0, "جواب", [])]
    assert result.warnings == []


def test_a_question_continued_on_the_next_page_is_merged():
    readings = [
        {"page_kind": "questions", "questions": [_q("1", "الف", 20.0)], "answers": []},
        {"page_kind": "questions", "questions": [_q("1", "ب", None, figures=[[0, 0, 0.5, 0.5]])], "answers": []},
        {"page_kind": "key", "questions": [], "answers": [_a("1")]},
    ]
    pages = [_page(0), _page(1), _page(0, "key")]
    result = extract_exam(pages, lambda p: readings[p.index if p.source == "questions" else 2])
    (q,) = result.questions
    assert q.body_md == "الف\n\nب" and q.max_score == 20.0
    assert [(f.page_index, f.source) for f in q.figures] == [(1, "questions")]


def test_mismatches_become_warnings_not_failures():
    readings = [
        {"page_kind": "questions", "questions": [_q("1", score=1.5), _q("2", score=None)], "answers": []},
        {"page_kind": "key", "questions": [], "answers": [_a("1"), _a("9")]},
    ]
    result = extract_exam([_page(0), _page(0, "key")],
                          lambda p: readings[0 if p.source == "questions" else 1])
    text = "\n".join(result.warnings)
    assert "سؤال 2: پاسخی" in text
    assert "سؤال 2: بارم" in text
    assert "پاسخ 9" in text
    assert "جمع بارم" in text
    assert len(result.questions) == 2


def test_an_unreadable_page_is_skipped_with_a_warning():
    def read(p):
        if p.index == 1:
            raise vision.VisionError("cut off")
        return {"page_kind": "questions", "questions": [_q("1", score=20)], "answers": []}
    result = extract_exam([_page(0), _page(1)], read)
    assert len(result.questions) == 1
    assert any("صفحهٔ 2" in w and "cut off" in w for w in result.warnings)


def test_combined_pdf_pages_are_sorted_by_what_vision_says_they_are():
    readings = [
        {"page_kind": "questions", "questions": [_q("1", score=20)], "answers": []},
        {"page_kind": "key", "questions": [], "answers": [_a("1")]},
    ]
    result = extract_exam([_page(0, "combined"), _page(1, "combined")], lambda p: readings[p.index])
    assert result.questions[0].answer_md == "جواب" and result.warnings == []


def test_a_key_page_inside_the_questions_file_is_flagged():
    result = extract_exam([_page(0, "questions")],
                          lambda p: {"page_kind": "key", "questions": [], "answers": []})
    assert any("جور نیست" in w for w in result.warnings)


def test_crop_figure_writes_a_png_and_refuses_an_empty_box(tmp_path):
    out = tmp_path / "e" / "q1-1.png"
    crop_figure(_page(0), [0.1, 0.1, 0.5, 0.5], str(out))
    assert out.read_bytes()[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        crop_figure(_page(0), [0.5, 0.5, 0.5, 0.9], str(tmp_path / "x.png"))


def test_read_page_json_retries_once_then_refuses(monkeypatch):
    calls = []
    def fake(payload):
        calls.append(payload)
        return {"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}
    monkeypatch.setattr(vision, "_post_chat", fake)
    with pytest.raises(vision.VisionError):
        vision.read_page_json(b"png", "prompt")
    assert len(calls) == 2


def test_read_page_json_returns_the_object(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: {"choices": [{
        "finish_reason": "stop", "message": {"content": '```json\n{"page_kind": "other"}\n```'}}]})
    assert vision.read_page_json(b"png", "prompt") == {"page_kind": "other"}


# ---- one bad row must not drop its page ------------------------------------
def test_an_empty_label_row_is_skipped_with_a_warning_not_the_page():
    reading = {"page_kind": "questions", "questions": [_q("1", score=20.0), _q("", "بی‌شماره")],
               "answers": []}
    result = extract_exam([_page(0)], lambda p: reading)
    assert [q.label for q in result.questions] == ["1"]
    assert "فایل سؤال صفحهٔ 1: یک ردیف بدون شماره یا متن نادیده گرفته شد." in result.warnings


def test_a_bad_answer_row_is_skipped_too():
    reading = {"page_kind": "key", "questions": [],
               "answers": [_a("1"), {"label": "2", "answer_md": " ", "pages": []}]}
    result = extract_exam([_page(0, "key")], lambda p: reading)
    assert any("یک ردیف بدون شماره یا متن نادیده گرفته شد" in w for w in result.warnings)
    assert not any("خوانده نشد" in w for w in result.warnings)


def test_a_figure_only_continuation_merges_keeping_figure_and_body():
    readings = [
        {"page_kind": "questions", "questions": [_q("1", "الف", 20.0)], "answers": []},
        {"page_kind": "questions", "questions": [_q("1", "", None, figures=[[0, 0, 0.5, 0.5]])],
         "answers": []},
    ]
    result = extract_exam([_page(0), _page(1)], lambda p: readings[p.index])
    [q] = result.questions
    assert q.body_md == "الف" and len(q.figures) == 1
    assert not any("نادیده" in w for w in result.warnings)


def test_a_figure_only_question_keeps_an_empty_body():
    reading = {"page_kind": "questions", "questions": [_q("1", "", 5.0, figures=[[0, 0, 1, 1]])],
               "answers": []}
    [q] = extract_exam([_page(0)], lambda p: reading, total_score=5.0).questions
    assert q.body_md == "" and len(q.figures) == 1


def test_an_unknown_page_kind_still_drops_the_page():
    result = extract_exam([_page(0)], lambda p: {"page_kind": "weird"})
    assert result.questions == []
    assert any("خوانده نشد" in w for w in result.warnings)


def test_page_prompt_demands_verbatim_copy_and_marks_outside_math():
    from ai.config.prompts import get_prompt
    prompt = get_prompt("final_exam.page")
    assert "NEVER correct spelling" in prompt
    assert "OUTSIDE $...$" in prompt
