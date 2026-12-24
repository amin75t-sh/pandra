#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Page-map builder tests: footer evidence, offset fit, structural front matter."""
import hashlib
import json

import fitz


def test_map_builder_offset_and_structural(tmp_path):
    from ai.primary.map_builder import build_book_map
    from ai.primary.review import load_page_map, resolve_printed_page

    path = tmp_path / "book.pdf"
    doc = fitz.open()
    for i in range(1, 7):
        page = doc.new_page(width=300, height=400)
        if i == 1:  # cover without a number
            page.insert_text((70, 200), "cover", fontsize=12)
        else:
            page.insert_text((140, 382), str(i + 4), fontsize=10)  # printed 5..10
    doc.save(path)
    doc.close()

    class Book:
        code = "999"
        pages = 6

        def __init__(self, pdf_path):
            self.path = pdf_path

    maps_dir = tmp_path / "maps"
    maps_dir.mkdir()
    page_map = build_book_map(Book(path), existing={"structural_pages": [1]})
    assert page_map["printed_offset"] == 4
    assert page_map["segments"][0]["from_pdf"] == 2
    assert page_map["segments"][0]["to_pdf"] == 6
    assert page_map["structural_pages"] == [1]
    assert resolve_printed_page(6, page_map) == 10
    assert resolve_printed_page(1, page_map) is None
    (maps_dir / "999.json").write_text(json.dumps(page_map), encoding="utf-8")
    loaded = load_page_map("999", maps_dir)
    assert resolve_printed_page(3, loaded) == 7
