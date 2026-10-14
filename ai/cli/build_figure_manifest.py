#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build ai/output/figures/manifest.json from a batch figure-extraction run
(ai.cli.extract_figures --batch).

First attempt attached a page's figure to EVERY chunk overlapping that page
-- across 9 books that put a figure on 62% of ALL chunks (1536/2478), most
of them with no actual connection between the chunk's content and the
crop (a page-level join, not a content join). That's not a targeted
feature, that's decoration on every other answer -- rejected after a
random-sample check (see conversation for the physics_12 p48 case: an
exercise chunk that *names* a figure the crop doesn't even show).

Fix: only attach a figure to a chunk that itself contains a numbered
"شکل N" reference (measured: 668/2478 chunks, concentrated in
physics/biology -- ریاضی books mostly show figures inline without a
numbered callout, so they get almost none, which matches how those books
actually read). This is still a page-level crop, not a per-figure-number
match (extract_figures.py never reads a figure's own printed number), so
the caption stays generic -- "شکل" -- never a fabricated figure ID or a
description of content nobody looked at.

Usage:
  python3 -m ai.cli.build_figure_manifest --book riazi_11
  python3 -m ai.cli.build_figure_manifest --book riazi_11 --book physics_11 ...
"""
import argparse, json, os, re

from ai.config import OUTPUT_DIR, get_book_meta
from ai.config.subjects import MATH_SUBJECTS

FIGURES_DIR = os.path.join(OUTPUT_DIR, "figures")
MANIFEST_PATH = os.path.join(FIGURES_DIR, "manifest.json")
_PAGE_RE = re.compile(r"^p(\d+)\.png$")
# a NUMBERED figure callout ("شکل 1ــ2", "شکل1ــ"), not the bare word "شکل"
# (which is also ordinary Persian for "shape" -- "شکل بازه", "شکل مقابل").
_FIGREF_RE = re.compile(r"(?:شکل|نقشه|تصویر)[ٔه\s\u200c\x08]{0,3}[۰-۹0-9]")
# ریاضی-family (and map) books never number their figures; they point at them
# («شکل مقابل»، «مطابق شکل»، «نمودار زیر»). Still never the bare word «شکل».
_Z = r"[\s\u200c]*"
_DEICTIC_RE = re.compile(
    rf"(?:شکل|نمودار|نمودارهای|نقشه|نقشهٔ|نقشه‌های|تصویر|تصاویر|عکس){_Z}"
    rf"(?:مقابل|روبه{_Z}رو|رو{_Z}به{_Z}رو|زیر|بالا|داده{_Z}شده)"
    rf"|(?:مطابق|در|به)\s+(?:شکل|نمودار|نقشه|تصویر){_Z}(?:مقابل|روبه|زیر|بالا)")
# Geography and history point at their maps and photos the same way.
_POINTING_SUBJECTS = MATH_SUBJECTS | {"جغرافیا", "تاریخ", "تاریخ معاصر"}


def refers_to_figure(text: str, math_book: bool) -> bool:
    """A chunk earns its page's crop only when it points at a figure."""
    return bool(_FIGREF_RE.search(text) or (math_book and _DEICTIC_RE.search(text)))


def _chunks_path(book_id):
    return os.path.join(OUTPUT_DIR, "books", book_id, "chunks_clean.jsonl")


def build_for_book(book_id):
    math_book = get_book_meta(book_id=book_id).get("subject") in _POINTING_SUBJECTS
    book_dir = os.path.join(FIGURES_DIR, book_id)
    if not os.path.isdir(book_dir):
        print(f"[{book_id}] no figures directory, skipping")
        return {}
    pages = {}
    for fname in os.listdir(book_dir):
        m = _PAGE_RE.match(fname)
        if m:
            pages[int(m.group(1))] = f"{book_id}/{fname}"
    if not pages:
        print(f"[{book_id}] no batch-extracted figures found, skipping")
        return {}

    entries = {}
    n_chunks = 0
    with open(_chunks_path(book_id), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            c = json.loads(line)
            # OCR'd chunks (the hard pages, where most figures are) carry only
            # normalized_text; reading `text` alone skipped every one of them.
            if not refers_to_figure(c.get("text") or c.get("normalized_text") or "", math_book):
                continue
            p0, p1 = c.get("page_start"), c.get("page_end") or c.get("page_start")
            hit_page = None
            for p in range(p0, p1 + 1):
                if p in pages:
                    hit_page = p
                    break
            if hit_page is None:
                continue
            entries[c["id"]] = {"path": pages[hit_page], "caption": "شکل"}
            n_chunks += 1
    print(f"[{book_id}] {len(pages)} figures -> {n_chunks} chunks")
    return entries


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", action="append", required=True)
    a = ap.parse_args()

    manifest = {}
    if os.path.exists(MANIFEST_PATH):
        with open(MANIFEST_PATH, encoding="utf-8") as f:
            manifest = json.load(f)

    for book_id in a.book:
        bm = get_book_meta(book_id=book_id)
        prefix = bm["chunk_id_prefix"] + "-"
        # a re-run (e.g. after an OCR pass replaces some chunk ids) must DROP
        # this book's stale entries first -- update() alone leaves orphans
        # pointing at chunk ids that no longer exist (found via a manifest
        # audit after ocr_stem_hardpages.py; see project_corpus_expansion
        # memory).
        stale = [cid for cid in manifest if cid.startswith(prefix)]
        for cid in stale:
            del manifest[cid]
        manifest.update(build_for_book(book_id))

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"manifest: {len(manifest)} chunk entries -> {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
