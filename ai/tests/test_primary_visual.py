#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T05: visual association, selective OCR budget/cache and QA report."""
import json
from pathlib import Path

import pytest

from ai.primary.units import Unit, compute_content_hash


class Book:
    def __init__(self, code="405", grade="4", subject_id="math", title="ریاضی", pages=160):
        self.code = code
        self.book_id = f"primary_1405_{code}"
        self.grade = grade
        self.subject_id = subject_id
        self.display_title = title
        self.academic_year = "1405-1406"
        self.sha256 = "b" * 64
        self.pages = pages


def _unit(book, pdf_page, printed, bbox, text, *, uid, kind="exercise", section="تمرین",
          exercise_no=None, parent_id=None, order=0, requires_visual=True):
    span = {"pdf_page": pdf_page, "printed_page": printed, "order": order,
            "bbox": list(bbox)}
    return Unit(
        unit_id=uid, parent_id=parent_id, book_id=book.book_id,
        education_level="primary", academic_year=book.academic_year,
        grade=book.grade, subject_id=book.subject_id, chapter_id=None,
        lesson_id=None, section=section, exercise_no=exercise_no, part=None,
        kind=kind, sequence=0, pdf_page=pdf_page, printed_page=printed,
        bbox=list(bbox), spans=[span], figure_ids=[], requires_visual=requires_visual,
        raw_text=text, search_text=text, source_sha256=book.sha256,
        content_hash="", method="layout_rules", confidence=0.8, review_status="auto",
    )


def _image_block(bbox, figure_id, order=0):
    return {
        "text": "", "lines": [], "kind": "image", "bbox": list(bbox),
        "column_id": "image", "reading_order": order, "direction": "ltr",
        "is_heading": False, "font_size": 0.0, "warnings": [], "errors": [],
        "line_boxes": [], "figure_id": figure_id,
    }


def _page(book, pdf_page, printed, blocks, *, status="content", reasons=None,
          method="text_pdf", title_raw=None):
    from ai.primary.pages import Page

    return Page(
        book_id=book.book_id, pdf_page=pdf_page, printed_page=printed,
        chapter_id=None, lesson_id=None, status=status, reasons=list(reasons or []),
        method=method, review_status="auto", blocks=blocks,
        title_raw=title_raw,
        source_sha256=book.sha256,
    )


def _figures(unit):
    return set(unit.figure_ids)


def test_primary_visual_contract(tmp_path):
    from ai.primary.visual import review_regions, estimate_extraction

    book = Book()
    page = _page(book, 48, 42, [
        _image_block([0.55, 0.07, 0.9, 0.14], "squares-row-1", order=0),
        _image_block([0.55, 0.34, 0.9, 0.44], "circles-row-2", order=1),
    ])
    writing_q1 = _unit(book, 48, 42, [0.05, 0.02, 0.5, 0.06],
                       "1- شکل‌های مربع را رنگ کنید.", uid="w-q1",
                       section="فرهنگ نوشتن", exercise_no="1", order=0)
    writing_q2 = _unit(book, 48, 42, [0.05, 0.22, 0.5, 0.26],
                       "2- شکل‌های مربع را بشمارید.", uid="w-q2",
                       section="فرهنگ نوشتن", exercise_no="2", order=1)
    practice_q2 = _unit(book, 48, 42, [0.05, 0.27, 0.5, 0.33],
                        "2- کدام شکل از نصف کوچک‌تر است؟", uid="p-q2",
                        section="تمرین", exercise_no="2", order=2)
    units = [writing_q1, writing_q2, practice_q2]

    estimate = estimate_extraction([page], units)
    assert estimate.provider_calls == 0
    assert estimate.planned_calls == 0  # images alone are not an OCR trigger

    result = review_regions(page, units, provider=None, budget=0,
                            cache_dir=tmp_path / "cache")
    assert result.provider_calls == 0
    assert _figures(practice_q2) == {"circles-row-2"}
    assert "squares-row-1" not in _figures(practice_q2)
    assert _figures(writing_q1) == {"squares-row-1"}
    # figure ids are recorded on the figure record with bbox and page
    fig = [f for f in result.figures if f["figure_id"] == "circles-row-2"][0]
    assert fig["pdf_page"] == 48 and fig["printed_page"] == 42
    assert len(fig["bbox"]) == 4


def test_bottle_vs_shore_figures_stay_independent(tmp_path):
    from ai.primary.visual import review_regions

    book = Book(code="306", grade="3", subject_id="science", title="علوم تجربی", pages=128)
    page = _page(book, 51, 51, [
        _image_block([0.6, 0.24, 0.85, 0.38], "bottle-stack-1", order=0),
        _image_block([0.6, 0.60, 0.85, 0.76], "beach-scene-1", order=1),
    ])
    experiment = _unit(book, 51, 51, [0.05, 0.06, 0.55, 0.20],
                       "دو بطری بردارید و در یکی آب بریزید. شکل بطری‌ها را ببینید.",
                       uid="exp", kind="experiment", section="فعالیت", order=0)
    thinking = _unit(book, 51, 51, [0.05, 0.44, 0.55, 0.56],
                     "به تصاویر زیر نگاه کنید. در کدام محل تبخیر سریع‌تر است؟",
                     uid="think", kind="thinking_station", section="ایستگاه فکر", order=1)
    review_regions(page, [experiment, thinking], provider=None, budget=0,
                   cache_dir=tmp_path / "cache")
    assert _figures(experiment) == {"bottle-stack-1"}
    assert _figures(thinking) == {"beach-scene-1"}
    assert _figures(experiment).isdisjoint(_figures(thinking))


class FakeProvider:
    name = "fake-vision"
    model = "fake-1"

    def __init__(self, text="کسر ۱/۲ یعنی نصف", confidence=0.95, raise_error=False):
        self.text = text
        self.confidence = confidence
        self.raise_error = raise_error
        self.ocr_calls = 0
        self.retries = 0

    def read_region(self, page, region, prompt_version="v1"):
        self.ocr_calls += 1
        if self.raise_error:
            raise RuntimeError("provider timeout")
        return {"text": self.text, "confidence": self.confidence}


def test_ocr_estimate_cache_and_fraction_preserved(tmp_path):
    from ai.primary.visual import review_regions, estimate_extraction

    book = Book()
    page = _page(book, 48, 42, [], status="review", reasons=["broken_fraction"],
                 method="text_pdf")
    unit = _unit(book, 48, 42, [0.1, 0.2, 0.8, 0.5], "3\n4 کسر را بخوانید.",
                 uid="frac-unit", order=0)

    offline = estimate_extraction([page], [unit])
    assert offline.provider_calls == 0
    remote = estimate_extraction([page], [unit], allow_remote=True, max_requests=10)
    assert remote.provider_calls == 1
    assert remote.input_tokens > 0 and remote.output_tokens > 0

    provider = FakeProvider()
    cache = tmp_path / "ocr-cache"
    first = review_regions(page, [unit], provider=provider, budget=5,
                           cache_dir=cache, prompt_version="v1")
    assert first.provider_calls == 1
    assert first.status == "ok"
    region = first.regions[0]
    assert "۱/۲" in region["ocr_raw"] and "۱/۲" in region["ocr_text"]
    assert "3\n4" in unit.raw_text  # original text is preserved separately
    assert list(cache.glob("*.json"))
    calls_after_first_run = provider.ocr_calls

    replay = review_regions(page, [unit], provider=provider, budget=5,
                            cache_dir=cache, prompt_version="v1")
    calls_after_replay = provider.ocr_calls
    assert calls_after_replay == calls_after_first_run
    assert replay.cache_hits == 1 and replay.provider_calls == 0
    assert replay.regions[0]["ocr_raw"] == region["ocr_raw"]
    assert "3\n4" in unit.raw_text


def test_failed_ocr_preserves_raw_and_reports_review(tmp_path):
    from ai.primary.visual import review_regions
    from ai.primary.quality import build_qa

    book = Book()
    page = _page(book, 48, 42, [], status="review", reasons=["broken_fraction"])
    unit = _unit(book, 48, 42, [0.1, 0.2, 0.8, 0.5], "3\n4 کسر را بخوانید.",
                 uid="frac-unit", order=0)
    provider = FakeProvider(text="خراب ��� متن", confidence=0.2)
    result = review_regions(page, [unit], provider=provider, budget=3,
                            cache_dir=tmp_path / "cache")
    assert result.status == "review"
    assert result.failures
    assert result.regions[0]["status"] == "review"
    assert "3\n4" in unit.raw_text  # failed OCR never overwrites the original

    qa = build_qa([book], [page], [unit], result.figures, ocr_regions=result.regions,
                  failures=result.failures)
    assert qa["ocr_corruption"]["count"] >= 1
    assert any(r.get("region_id") == result.regions[0]["region_id"]
               for r in qa["ocr_corruption"]["items"])


def test_provider_exception_and_budget_exhaustion(tmp_path):
    from ai.primary.visual import review_regions

    book = Book()
    page = _page(book, 48, 42, [], status="review", reasons=["broken_fraction"])
    unit = _unit(book, 48, 42, [0.1, 0.2, 0.8, 0.5], "3\n4", uid="u1")
    provider = FakeProvider(raise_error=True)
    failed = review_regions(page, [unit], provider=provider, budget=1,
                            cache_dir=tmp_path / "c1")
    assert failed.status == "review"
    assert failed.failures and failed.provider_calls == 1
    assert "3\n4" in unit.raw_text

    # budget zero / no provider => no paid call, unresolved region flagged
    offline = review_regions(page, [unit], provider=FakeProvider(), budget=0,
                             cache_dir=tmp_path / "c2")
    assert offline.provider_calls == 0
    assert offline.status == "review"


def test_ocr_eligibility_is_not_based_on_method_name():
    from ai.primary.visual import estimate_extraction

    book = Book()
    clean_with_images = _page(book, 10, 4, [
        _image_block([0.1, 0.1, 0.4, 0.3], "img-1"),
        _image_block([0.5, 0.1, 0.9, 0.3], "img-2"),
    ], status="content", method="text_pdf")
    unit = _unit(book, 10, 4, [0.1, 0.4, 0.8, 0.6], "متن سالم درس.", uid="u-clean")
    assert estimate_extraction([clean_with_images], [unit],
                               allow_remote=True, max_requests=5).provider_calls == 0

    # method name "ocr" alone does not suppress/force a decision; page reasons do
    clean_marked_ocr = _page(book, 11, 5, [], status="content", method="ocr")
    assert estimate_extraction([clean_marked_ocr], [], allow_remote=True,
                               max_requests=5).provider_calls == 0

    broken_text_pdf = _page(book, 12, 6, [], status="review",
                            reasons=["broken_fraction"], method="text_pdf")
    broken_unit = _unit(book, 12, 6, [0.1, 0.2, 0.8, 0.5], "3\n4", uid="u-broken")
    assert estimate_extraction([broken_text_pdf], [broken_unit], allow_remote=True,
                               max_requests=5).provider_calls == 1


def test_qa_report_coverage_links_noise_and_titles():
    from ai.primary.quality import build_qa

    book = Book(pages=3)
    pages = [
        _page(book, 1, 1, [], status="content", title_raw="درس اول"),
        _page(book, 2, 2, [], status="content", title_raw="پسسس‌انداز"),
    ]
    good = _unit(book, 1, 1, [0.1, 0.1, 0.5, 0.2], "متن سالم با \x07 نویز کنترلی", uid="u1")
    good.parent_id = "missing-parent"
    good.figure_ids = ["missing-figure"]
    dup = _unit(book, 2, 2, [0.1, 0.1, 0.5, 0.2], "متن دوم", uid="u1")
    qa = build_qa([book], pages, [good, dup], [])
    assert qa["coverage"]["books"][book.book_id]["missing_pages"] == [3]
    assert qa["coverage"]["coverage_pct"] < 100
    broken = qa["broken_links"]["items"]
    kinds = {b["kind"] for b in broken}
    assert "broken_parent" in kinds and "broken_figure" in kinds
    assert "duplicate_unit_id" in kinds
    assert qa["noise"]["count"] >= 1
    assert qa["duplicated_glyph_titles"]["items"][0]["raw_title"] == "پسسس‌انداز"
    assert qa["duplicated_glyph_titles"]["items"][0]["display_title"] == "پس‌انداز"


def test_visual_cli_estimate_and_extract_offline(tmp_path):
    from ai.cli import primary_v2
    from ai.primary.catalog import load_catalog

    import shutil, hashlib
    import fitz

    # tiny one-page fixture catalog + page ledger via scan
    root = tmp_path / "catalog"
    (root / "4").mkdir(parents=True)
    doc = fitz.open()
    p = doc.new_page(width=400, height=600)
    p.insert_text((50, 80), "1- fraction exercise 3", fontsize=12)
    p.insert_text((50, 95), "4", fontsize=12)
    p.draw_rect(fitz.Rect(80, 200, 250, 320), color=(0, 0, 1))
    data = doc.tobytes()
    doc.close()
    rel = "4/4-math-405.pdf"
    (root / rel).write_bytes(data)
    (root / "manifest.json").write_text(json.dumps({
        "source": "test", "year": "1405-1406",
        "books": [{"grade": "4", "code": "405", "title": "ریاضی", "file": rel,
                   "bytes": len(data), "pages": 1,
                   "sha256": hashlib.sha256(data).hexdigest()}],
    }, ensure_ascii=False), encoding="utf-8")
    out_root = tmp_path / "v2"
    rc = primary_v2.main(["scan", "--codes", "405", "--run-id", "r1", "--root", str(root),
                          "--out-root", str(out_root)])
    assert rc == 0
    rc = primary_v2.main(["estimate", "--codes", "405", "--run-id", "r1",
                          "--root", str(root), "--out-root", str(out_root)])
    assert rc == 0
    est = json.loads((out_root / "staging" / "r1" / "estimate.json").read_text(encoding="utf-8"))
    assert est["provider_calls"] == 0
    rc = primary_v2.main(["extract", "--codes", "405", "--run-id", "r1",
                          "--root", str(root), "--out-root", str(out_root)])
    assert rc == 0
    staging = out_root / "staging" / "r1"
    assert (staging / "qa.json").exists()
    assert (staging / "units.jsonl").exists()
    assert (staging / "figures.jsonl").exists()
    qa = json.loads((staging / "qa.json").read_text(encoding="utf-8"))
    assert qa["coverage"]["missing_pages_total"] == 0
