#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T03: every primary PDF page has exactly one accounted-for row."""
import hashlib
import json
from pathlib import Path

import fitz
import pytest


def _make_book(tmp_path, pages_builder, code="405", grade="4", page_count=None):
    """Write a real PDF + manifest fixture and return (Book, root)."""
    root = tmp_path / f"books-{code}"
    rel_dir = root / grade
    rel_dir.mkdir(parents=True, exist_ok=True)
    rel = f"{grade}/{grade}-math-{code}.pdf"
    path = root / rel
    doc = fitz.open()
    pages_builder(doc)
    if page_count is not None:
        assert doc.page_count == page_count
    data = doc.tobytes()
    doc.close()
    path.write_bytes(data)
    manifest = {
        "source": "test", "year": "1405-1406",
        "books": [{
            "grade": grade, "code": code, "title": "ریاضی",
            "file": rel, "bytes": len(data), "pages": page_count or 1,
            "sha256": hashlib.sha256(data).hexdigest(),
        }],
    }
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    from ai.primary.catalog import load_catalog
    return load_catalog(root)[code]


def _persian_font():
    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def _insert(page, x, y, text, size=12):
    font = _persian_font()
    if font:
        page.insert_text((x, y), text, fontname="persian", fontfile=font, fontsize=size)
    else:
        page.insert_text((x, y), text, fontsize=size)


def test_blank_image_fraction_and_multicolumn_pages(tmp_path):
    from ai.primary.pages import scan_book

    def build(doc):
        # page 1: blank
        doc.new_page(width=400, height=600)
        # page 2: image-only (no text layer)
        p2 = doc.new_page(width=400, height=600)
        p2.draw_rect(fitz.Rect(80, 100, 320, 420), color=(1, 0, 0), fill=(0.9, 0.8, 0.7))
        # page 3: broken fraction (numerator/denominator on adjacent lines)
        p3 = doc.new_page(width=400, height=600)
        _insert(p3, 100, 120, "fraction exercise")
        _insert(p3, 100, 170, "3", size=14)
        _insert(p3, 100, 183, "4", size=14)
        # page 4: two clean columns (RTL: right column read first)
        p4 = doc.new_page(width=400, height=600)
        for i in range(5):
            p4.insert_text((230, 100 + i * 24), f"right column line {i}", fontsize=10)
            p4.insert_text((40, 100 + i * 24), f"left column line {i}", fontsize=10)

    book = _make_book(tmp_path, build, page_count=4)
    pages = list(scan_book(book, maps_dir=tmp_path / "empty-maps"))
    assert len(pages) == 4
    assert [p.pdf_page for p in pages] == [1, 2, 3, 4]

    blank, image_only, fraction, multicol = pages
    assert blank.status == "blank"
    assert blank.method == "blank"
    assert image_only.status == "review"
    assert "image_only" in image_only.reasons
    assert "broken_fraction" in fraction.reasons
    assert fraction.status == "review"
    assert "multi_column" in multicol.reasons
    assert multicol.status == "content"
    # RTL reading order: right column blocks before left column blocks
    text_order = [b["text"] for b in multicol.blocks if b["kind"] == "text"]
    assert any("right column" in t for t in text_order[:1])
    assert multicol.blocks[0]["column_id"] in ("col_right", "main")


def test_fraction_and_rtl_normalization_helpers():
    from ai.primary.layout import detect_direction
    from ai.primary.review import normalize_title

    assert detect_direction("سلام دنیا") == "rtl"
    assert detect_direction("hello world") == "ltr"
    norm = normalize_title("پسسس‌انداز")
    assert norm["raw"] == "پسسس‌انداز"
    assert norm["display"] == "پس‌انداز"
    assert norm["search"] == "پس‌انداز"
    # Arabic yeh/kaf fold to Persian forms in display and search
    folded = normalize_title("كتاب ي فارسي")
    assert folded["display"] == "کتاب ی فارسی"


def test_page_map_offsets_and_exceptions(tmp_path):
    from ai.primary.pages import scan_book, index_pages

    def build(doc):
        for i in range(48):
            p = doc.new_page(width=300, height=400)
            if i < 10:
                p.insert_text((100, 40), f"0:page {i+1}", fontsize=10)
            elif i < 47:
                p.insert_text((100, 40), f"text page {i+1}", fontsize=10)
            else:
                p.insert_text((100, 40), "text page 48", fontsize=10)

    book = _make_book(tmp_path, build, page_count=48)
    maps = tmp_path / "maps"
    maps.mkdir()
    (maps / "405.json").write_text(json.dumps({
        "book_code": "405",
        "printed_offset": None,
        "segments": [
            {"from_pdf": 1, "to_pdf": 10, "offset": 0},
            {"from_pdf": 11, "to_pdf": 200, "offset": -6},
        ],
        "exceptions": {"47": 99},
        "structural_pages": [2],
        "blank_pages": [],
        "chapters": [{"chapter_id": "1", "title": "فصل اول", "from_pdf": 1, "to_pdf": 48}],
    }, ensure_ascii=False), encoding="utf-8")

    pages = list(scan_book(book, maps_dir=maps))
    page_map = index_pages(pages)
    assert page_map["405", 48].printed_page == 42
    assert page_map["405", 47].printed_page == 99
    assert page_map["405", 5].printed_page == 5
    assert page_map["405", 48].chapter_id == "1"
    # structural page marked by the reviewed map
    assert page_map["405", 2].status == "structural"
    assert page_map["405", 2].review_status == "reviewed"
    # unmapped page has no guessed printed number
    assert page_map["405", 1].printed_page == 1


def test_unmapped_printed_page_is_never_guessed(tmp_path):
    from ai.primary.pages import scan_book

    def build(doc):
        p = doc.new_page(width=300, height=400)
        p.insert_text((100, 40), "content", fontsize=10)

    book = _make_book(tmp_path, build, code="503", grade="5", page_count=1)
    page = next(scan_book(book, maps_dir=tmp_path / "no-maps"))
    assert page.printed_page is None
    assert page.status == "content"


def test_block_warning_propagates_to_page_status(tmp_path):
    from ai.primary.layout import LayoutBlock, LayoutResult
    from ai.primary.pages import scan_book

    def build(doc):
        p = doc.new_page(width=300, height=400)
        p.insert_text((100, 40), "content block", fontsize=10)

    book = _make_book(tmp_path, build, page_count=1)

    def fake_extractor(page):
        return LayoutResult(
            blocks=[LayoutBlock(text="content block", lines=["content block"],
                                bbox=(0.1, 0.1, 0.9, 0.2), column_id="main",
                                reading_order=0, kind="text", direction="ltr",
                                errors=["block_error"])],
            warnings=["multi_column_ambiguous"], is_multicolumn=True, column_count=2)

    page = next(scan_book(book, maps_dir=tmp_path / "empty-maps", extractor=fake_extractor))
    assert page.status == "review"
    assert "block_error" in page.reasons
    assert "multi_column_ambiguous" in page.reasons


def test_corrupted_extraction_becomes_error_page(tmp_path):
    from ai.primary.pages import scan_book

    def build(doc):
        doc.new_page(width=300, height=400)

    book = _make_book(tmp_path, build, page_count=1)

    def broken(page):
        raise RuntimeError("boom")

    page = next(scan_book(book, maps_dir=tmp_path / "empty-maps", extractor=broken))
    assert page.status == "error"
    assert "extract_error" in page.reasons
    assert page.review_status == "needs_review"


def test_scan_cli_writes_one_row_per_page(tmp_path):
    from ai.cli import primary_v2
    from ai.primary.pages import read_pages_jsonl

    def build(doc):
        p = doc.new_page(width=300, height=400)
        p.insert_text((100, 40), "hello", fontsize=10)

    book = _make_book(tmp_path, build, page_count=1)
    root = tmp_path / "fixture-books"
    root.mkdir()
    # copy fixture manifest + pdf under expected structure isn't needed: pass root directly
    import shutil
    src_root = tmp_path / "books-405"
    shutil.copytree(src_root, root / "set")
    out_root = tmp_path / "v2out"
    code = primary_v2.main(["scan", "--codes", "405", "--run-id", "scan-1",
                            "--root", str(root / "set"), "--out-root", str(out_root)])
    assert code == 0
    rows = read_pages_jsonl(out_root / "staging" / "scan-1" / "pages.jsonl")
    assert len(rows) == 1
    assert rows[0]["book_id"] == "primary_1405_405"
