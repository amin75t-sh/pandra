#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pre-seed ocr_literature.py's OCR cache with FREE direct-pdfplumber text for
pages whose extraction is clean, so the real (paid) vision-OCR run only pays for
pages that actually need it.

Why this exists: فارسی۱۱/۱۲ (new_books/farsi-11-111201.pdf, farsi-12-112201.pdf)
have a real PDF text layer -- prose pages extract perfectly via the same
RTL-fix pipeline used elsewhere in this repo. But poem/بیت lines are set in a
calligraphic embedded font whose glyphs don't map to real Unicode; pdfplumber
emits U+FFFD replacement characters for them. A page containing even one such
character is unusable and must go through vision OCR instead.

Detection: `"�" in extracted_text` (verified against hand-checked pages --
0 replacement chars on clean prose, 170-550 on garbled poem pages -- a token
length/short-word heuristic was tried first and false-positived on ordinary
Persian prose, which is naturally full of short function words).

Usage:
  python3 -m ai.cli.seed_text_layer_cache --book farsi_11
  python3 -m ai.cli.seed_text_layer_cache --book farsi_12
"""
import argparse, json, os
import pdfplumber

from ai.config import get_book_meta, book_pdf_path, OUTPUT_DIR
from ai.ingest.layout import extract_words_with_bboxes, group_words_into_lines, line_units
from ai.common.persian_text import fix_rtl_units, normalize_persian_text

BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")


def page_text(page):
    return "\n".join(normalize_persian_text(fix_rtl_units(line_units(l)))
                      for l in group_words_into_lines(extract_words_with_bboxes(page)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    a = ap.parse_args()

    bm = get_book_meta(book_id=a.book)
    pdf_path = book_pdf_path(bm)
    out_dir = os.path.join(BOOKS_OUT, a.book)
    os.makedirs(out_dir, exist_ok=True)
    ocr_path = os.path.join(out_dir, "ocr_pages.jsonl")
    offset = bm.get("printed_offset") or 0

    existing = set()
    if os.path.exists(ocr_path):
        for l in open(ocr_path, encoding="utf-8"):
            existing.add(json.loads(l)["pdf_page"])

    pdf = pdfplumber.open(pdf_path)
    seeded = skipped_existing = needs_ocr = 0
    with open(ocr_path, "a", encoding="utf-8") as f:
        for i, page in enumerate(pdf.pages, 1):
            if i in existing:
                skipped_existing += 1
                continue
            txt = page_text(page)
            if not txt.strip() or "�" in txt:
                needs_ocr += 1
                continue
            f.write(json.dumps({"pdf_page": i, "printed": i - offset, "text": txt},
                                ensure_ascii=False) + "\n")
            seeded += 1
    print(f"[{a.book}] {len(pdf.pages)} pages: seeded {seeded} clean pages free, "
          f"{skipped_existing} already cached, {needs_ocr} left for real OCR")


if __name__ == "__main__":
    main()
