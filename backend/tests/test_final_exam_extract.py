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


def test_read_page_json_retries_then_refuses(monkeypatch):
    calls = []
    def fake(payload):
        calls.append(payload)
        return {"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}
    monkeypatch.setattr(vision, "_post_chat", fake)
    with pytest.raises(vision.VisionError):
        vision.read_page_json(b"png", "prompt")
    assert len(calls) == vision.INGEST_PAGE_ATTEMPTS == 3


def test_read_page_json_survives_two_empty_replies(monkeypatch):
    replies = [{"choices": [{"finish_reason": None, "message": {"content": ""}}]}] * 2 + [
        {"choices": [{"finish_reason": "stop", "message": {"content": '{"page_kind": "other"}'}}]}]
    monkeypatch.setattr(vision, "_post_chat", lambda payload: replies.pop(0))
    assert vision.read_page_json(b"png", "prompt") == {"page_kind": "other"}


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


# ---- Hybrid extraction: PDF text layer -------------------------------------
def _write_pdf(path, pages_text):
    """Tiny real PDF (Helvetica text, one string per page)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages_text)))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages_text)} >>")
    font_id = 3 + 2 * len(pages_text)
    for i, text in enumerate(pages_text):
        stream = f"BT /F1 10 Tf 20 150 Td ({text}) Tj ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 200] "
                    f"/Contents {4 + 2 * i} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)


LONG = "The quick brown fox jumps over the lazy dog while reading exam question number one and then reading question number two"


def test_render_pdf_fills_the_text_layer_and_blanks_a_thin_one(tmp_path):
    from ai.ingest.final_exam_pages import render_pdf
    pdf = tmp_path / "t.pdf"
    _write_pdf(pdf, [LONG, "tiny watermark"])
    pages = render_pdf(str(pdf), "questions")
    assert pages[0].text_layer == LONG
    assert "\r" not in pages[0].text_layer
    assert pages[1].text_layer == ""


def test_text_layer_is_nfkc_normalised_with_unix_newlines(monkeypatch, tmp_path):
    import ai.ingest.final_exam_pages as pg
    pdf = tmp_path / "t.pdf"
    _write_pdf(pdf, [LONG])
    raw = "ﻻﻻ" + "x" * 90 + "\r\nline two  \r\n"
    monkeypatch.setattr(pg, "_raw_text_layers", lambda path: [raw])
    page = pg.render_pdf(str(pdf), "questions")[0]
    assert page.text_layer.startswith("لالا")  # U+FEFB -> NFKC «لا»
    assert "\r" not in page.text_layer and "\n" in page.text_layer
    assert page.text_layer == page.text_layer.strip()


def test_text_layer_failure_leaves_blank_and_does_not_crash(monkeypatch, tmp_path):
    import ai.ingest.final_exam_pages as pg
    pdf = tmp_path / "t.pdf"
    _write_pdf(pdf, [LONG])
    def boom(path):
        raise RuntimeError("pdfium exploded")
    monkeypatch.setattr(pg, "_raw_text_layers", boom)
    pages = pg.render_pdf(str(pdf), "questions")
    assert len(pages) == 1 and pages[0].text_layer == ""


def _capture_payloads(monkeypatch):
    seen = []
    def fake(payload):
        seen.append(payload)
        return {"choices": [{"finish_reason": "stop", "message": {"content": '{"page_kind": "other"}'}}]}
    monkeypatch.setattr(vision, "_post_chat", fake)
    return seen


def test_read_page_json_appends_the_text_layer_after_the_image(monkeypatch):
    seen = _capture_payloads(monkeypatch)
    vision.read_page_json(b"png", "prompt", text_layer="قرامت")
    parts = seen[0]["messages"][0]["content"]
    assert [p["type"] for p in parts] == ["text", "image_url", "text"]
    assert parts[2]["text"] == "<<<TEXT_LAYER\nقرامت\nTEXT_LAYER>>>"


def test_read_page_json_without_a_text_layer_adds_no_part(monkeypatch):
    seen = _capture_payloads(monkeypatch)
    vision.read_page_json(b"png", "prompt")
    vision.read_page_json(b"png", "prompt", text_layer="")
    for payload in seen:
        assert [p["type"] for p in payload["messages"][0]["content"]] == ["text", "image_url"]


def test_page_prompt_makes_the_text_layer_authoritative():
    from ai.config.prompts import get_prompt
    prompt = get_prompt("final_exam.page")
    assert "TEXT_LAYER" in prompt and "AUTHORITATIVE" in prompt
    assert "If there is no TEXT_LAYER block, read the image as before." in prompt


# ---- a filtered page is read in two halves ---------------------------------
def _ruled_page():
    """A 100x200 white page with a full-width table rule at y=120."""
    img = Image.new("RGB", (100, 200), "white")
    for x in range(100):
        img.putpixel((x, 120), (0, 0, 0))
    return RenderedPage(0, "questions", img)


def test_a_content_filtered_page_is_read_as_two_halves_cut_on_a_rule():
    seen = []

    def read(page):
        seen.append(page.image.size)
        if len(seen) == 1:
            raise vision.VisionError("vision reply finish_reason='content_filter', refusing to use it")
        top = len(seen) == 2
        return {"page_kind": "questions",
                "questions": [_q("1" if top else "2", figures=[[0.1, 0.5, 0.9, 1.0]])]}

    result = extract_exam([_ruled_page()], read, total_score=2.0)
    assert seen == [(100, 200), (100, 120), (100, 80)]
    assert [m.label for m in result.questions] == ["1", "2"]
    top_box, bottom_box = (m.figures[0].bbox for m in result.questions)
    assert top_box == pytest.approx([0.1, 0.3, 0.9, 0.6])      # half fractions -> page fractions
    assert bottom_box == pytest.approx([0.1, 0.8, 0.9, 1.0])
    assert any("دو نیمه" in w for w in result.warnings)


def test_other_page_failures_are_not_retried_in_halves():
    calls = []

    def read(page):
        calls.append(page)
        raise vision.VisionError("vision reply finish_reason=None, refusing to use it")

    result = extract_exam([_ruled_page()], read)
    assert len(calls) == 1
    assert any("خوانده نشد" in w for w in result.warnings)
