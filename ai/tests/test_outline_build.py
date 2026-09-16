#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json

import pytest

from ai.outline.windows import ChapterPage, source_hash
from ai.outline.build import build_chapter_outline

PAGES = [
    ChapterPage(10, "حرکت هماهنگ ساده دوره تناوب بسامد نوسانگر " * 40),
    ChapterPage(11, "آونگ ساده طول آونگ شتاب گرانش " * 40),
    ChapterPage(12, "موج مکانیکی موج عرضی طول موج " * 40),
]


def _chat(sections):
    def fake(messages, max_tokens, temperature):
        return json.dumps({"sections": sections}, ensure_ascii=False)
    return fake


def test_grounded_proposal_yields_a_valid_outline_with_the_chapter_hash():
    chat = _chat([
        {"title": "حرکت هماهنگ ساده", "page_start": 10, "page_end": 10, "concepts": ["دوره تناوب", "بسامد"]},
        {"title": "آونگ ساده", "page_start": 11, "page_end": 11, "concepts": ["طول آونگ", "شتاب گرانش"]},
        {"title": "موج مکانیکی", "page_start": 12, "page_end": 12, "concepts": ["موج عرضی", "طول موج"]},
    ])
    outline, errors = build_chapter_outline("فیزیک ۳", "نوسان و امواج", PAGES, ["c2", "c1"], chat, "m")
    assert errors == []
    assert outline["source_hash"] == source_hash(["c1", "c2"]) and outline["model"] == "m"
    assert [s["section_key"] for s in outline["sections"]] == ["s1", "s2", "s3"]


def test_invented_section_title_is_reported_not_silently_accepted():
    chat = _chat([
        {"title": "حرکت هماهنگ ساده", "page_start": 10, "page_end": 10, "concepts": ["بسامد", "دوره تناوب"]},
        {"title": "انرژی هسته‌ای", "page_start": 11, "page_end": 11, "concepts": ["شکافت", "همجوشی"]},
        {"title": "موج مکانیکی", "page_start": 12, "page_end": 12, "concepts": ["موج عرضی", "طول موج"]},
    ])
    _, errors = build_chapter_outline("فیزیک ۳", "نوسان و امواج", PAGES, ["c1"], chat, "m")
    assert "TITLE_NOT_IN_PAGES:s2" in errors


def test_model_failure_on_a_window_becomes_an_error_code():
    def broken(messages, max_tokens, temperature):
        raise RuntimeError("finish_reason=content_filter")
    outline, errors = build_chapter_outline("فیزیک ۳", "نوسان", PAGES, ["c1"], broken, "m")
    assert outline is None and errors == ["EXTRACT_FAILED:RuntimeError"]


def _fake_outline():
    return {"source_hash": "h", "model": "m", "sections": []}, []


def test_chapter_error_is_recorded_and_later_chapters_still_run(monkeypatch, tmp_path):
    import ai.cli.build_chapter_outlines as cli

    monkeypatch.setattr(cli, "get_books_meta", lambda: [
        {"book_id": "book_a", "book": "Book A", "chapters": [
            {"chapter": "1", "title": "Ch1", "page_start": 1},
            {"chapter": "2", "title": "Ch2", "page_start": 20},
        ]},
    ])
    monkeypatch.setattr(cli, "chapter_label_coverage", lambda bid: 1.0)

    def fake_load(book_id, chapter):
        if chapter == "1":
            raise RuntimeError("boom")
        return [ChapterPage(20, "متن")], ["c1"]

    monkeypatch.setattr(cli, "load_chapter_pages", fake_load)
    monkeypatch.setattr(cli, "get_valid_outline", lambda *a, **k: None)
    monkeypatch.setattr(cli, "build_chapter_outline", lambda *a, **k: _fake_outline())
    monkeypatch.setattr(cli, "save_chapter_outline", lambda *a, **k: None)

    report_path = tmp_path / "report.json"
    monkeypatch.setattr("sys.argv", ["prog", "--books", "book_a", "--report", str(report_path)])

    assert cli.main() == 0

    rows = json.loads(report_path.read_text(encoding="utf-8"))
    statuses = {r["chapter"]: r["status"] for r in rows if "chapter" in r}
    assert statuses == {"1": "CHAPTER_ERROR", "2": "PASS"}


def test_book_error_is_recorded_and_next_book_still_runs(monkeypatch, tmp_path):
    import ai.cli.build_chapter_outlines as cli

    monkeypatch.setattr(cli, "get_books_meta", lambda: [
        {"book_id": "book_a", "book": "Book A", "chapters": [{"chapter": "1", "title": "Ch1", "page_start": 1}]},
        {"book_id": "book_b", "book": "Book B", "chapters": [{"chapter": "1", "title": "Ch1", "page_start": 1}]},
    ])

    def fake_coverage(book_id):
        if book_id == "book_a":
            raise RuntimeError("chroma down")
        return 1.0

    monkeypatch.setattr(cli, "chapter_label_coverage", fake_coverage)
    monkeypatch.setattr(cli, "load_chapter_pages", lambda book_id, chapter: ([ChapterPage(1, "متن")], ["c1"]))
    monkeypatch.setattr(cli, "get_valid_outline", lambda *a, **k: None)
    monkeypatch.setattr(cli, "build_chapter_outline", lambda *a, **k: _fake_outline())
    monkeypatch.setattr(cli, "save_chapter_outline", lambda *a, **k: None)

    report_path = tmp_path / "report.json"
    monkeypatch.setattr("sys.argv", ["prog", "--report", str(report_path)])

    assert cli.main() == 0

    rows = json.loads(report_path.read_text(encoding="utf-8"))
    book_rows = {r["book_id"]: r["status"] for r in rows if "chapter" not in r}
    chapter_rows = {r["book_id"]: r["status"] for r in rows if "chapter" in r}
    assert book_rows["book_a"] == "BOOK_ERROR"
    assert chapter_rows["book_b"] == "PASS"


def test_report_is_written_incrementally_so_a_crash_does_not_lose_earlier_rows(monkeypatch, tmp_path):
    import ai.cli.build_chapter_outlines as cli

    monkeypatch.setattr(cli, "get_books_meta", lambda: [
        {"book_id": "book_a", "book": "Book A", "chapters": [
            {"chapter": "1", "title": "Ch1", "page_start": 1},
            {"chapter": "2", "title": "Ch2", "page_start": 20},
            {"chapter": "3", "title": "Ch3", "page_start": 40},
        ]},
    ])
    monkeypatch.setattr(cli, "chapter_label_coverage", lambda book_id: 1.0)

    def fake_load(book_id, chapter):
        if chapter == "1":
            raise RuntimeError("boom")
        if chapter == "3":
            raise KeyboardInterrupt()
        return [ChapterPage(20, "متن")], ["c1"]

    monkeypatch.setattr(cli, "load_chapter_pages", fake_load)
    monkeypatch.setattr(cli, "get_valid_outline", lambda *a, **k: None)
    monkeypatch.setattr(cli, "build_chapter_outline", lambda *a, **k: _fake_outline())
    monkeypatch.setattr(cli, "save_chapter_outline", lambda *a, **k: None)

    report_path = tmp_path / "report.json"
    monkeypatch.setattr("sys.argv", ["prog", "--report", str(report_path)])

    with pytest.raises(KeyboardInterrupt):
        cli.main()

    rows = json.loads(report_path.read_text(encoding="utf-8"))
    statuses = {r["chapter"]: r["status"] for r in rows if "chapter" in r}
    assert statuses == {"1": "CHAPTER_ERROR", "2": "PASS"}


def test_books_flag_requires_at_least_one_value(monkeypatch):
    import ai.cli.build_chapter_outlines as cli

    monkeypatch.setattr("sys.argv", ["prog", "--books"])
    with pytest.raises(SystemExit):
        cli.main()
