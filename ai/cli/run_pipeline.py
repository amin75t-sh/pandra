#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Driver: process pages -> blocks -> records -> output files + QA report.

Multi-book aware. Each configured book in ai/books/ is extracted into its own
folder, and a combined chunks_clean.jsonl is written for embedding.

Output layout:
  output/books/<book_id>/chunks_clean.jsonl    per-book chunks
  output/books/<book_id>/extraction_report.*   per-book QA
  output/chunks_clean.jsonl                     COMBINED (all books) -> embeddings

Usage:
  python3 run_pipeline.py all                 # all books, all pages (+ combine)
  python3 run_pipeline.py --book shimi_10 all # one book, all pages
  python3 run_pipeline.py sample              # primary book, quick 8-page test
  python3 run_pipeline.py 11 12 13            # primary book, specific pages
"""
import sys, json, os
import pdfplumber
import ai.ingest.pipeline as TB
from ai.config import OUTPUT_DIR
from ai.config.subjects import MATH_SUBJECTS

# block types on which geometry-based formula reconstruction is worthwhile (blocks
# that actually carry formulas; prose/tables only yield noise)
_FORMULA_TYPES = {"formula", "equation", "worked_example", "example", "rule", "definition"}

BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")
COMBINED = os.path.join(OUTPUT_DIR, "chunks_clean.jsonl")


def process_page(page, page1, book_meta, chapters, printed_offset):
    """Return (records, page_diag) for one PDF page of a given book."""
    words = TB.extract_words_with_bboxes(page)
    if not words:
        return [], {"page": page1, "multicolumn": False, "needs_vision": False,
                    "reasons": [], "blocks": 0}
    blocks, is_multi = TB.detect_columns(words, page.width)
    blocks = TB.order_blocks_rtl(blocks)

    rendered = [TB.render_block(b) for b in blocks]
    needs_vision, reasons, page_conf = TB.detect_hard_pages(page, blocks, rendered)

    is_math = book_meta.get("subject") in MATH_SUBJECTS
    block_units = []
    for b, (text, meta, conf) in zip(blocks, rendered):
        if not text.strip():
            continue
        has_eq = any(m["kind"] == "equation" for m in meta)
        n_formula = sum(1 for m in meta if m["kind"] == "formula")
        is_sidebar = b.column_id != "main"
        typ = TB.classify_block_type(text, is_sidebar, has_eq, is_math=is_math)
        if is_math:
            # a formula-heavy block that isn't a recognised callout is a standalone
            # formula (atomic); we don't treat math formula stacks as "table".
            if typ in ("main_text", "sidebar") and (has_eq or n_formula >= 1):
                typ = "formula"
        elif typ in ("main_text", "sidebar") and n_formula >= 2:
            typ = "table"
        eq_text = "\n".join(l for l, m in zip(text.split("\n"), meta)
                            if m["kind"] == "equation") or None
        block_units.append({"block": b, "text": text, "type": typ, "conf": conf,
                            "needs_vision": needs_vision, "reasons": reasons,
                            "eq_text": eq_text, "page1": page1})

    chunked = TB.create_educational_chunks(block_units)
    records = []
    for seq, bu in enumerate(chunked):
        # math books: rebuild 2D formulas (lim/fractions/exponents/roots) from glyph
        # geometry into readable LaTeX. We reconstruct on formula-bearing blocks (not
        # prose/tables, which only produce noise); chemistry keeps its arrow handling.
        math_text = None
        if is_math and bu.get("_part", 0) == 0 and bu["type"] in _FORMULA_TYPES:
            b = bu["block"]
            raw = TB.reconstruct_region(page, (b.x0, b.y0, b.x1, b.y1))
            formulas = [f for f in raw if TB.is_clean_math(f)]
            if formulas:
                math_text = "  ؛  ".join(dict.fromkeys(formulas))   # dedup, keep order
            elif raw:
                # real math is present but couldn't be reconstructed cleanly -> flag
                # for vision instead of silently losing the formula
                r = bu["reasons"]
                bu = {**bu, "needs_vision": True,
                      "reasons": r if "formula_needs_vision" in r
                                 else list(r) + ["formula_needs_vision"]}
        records.append(TB.build_record(
            bu["text"], bu.get("eq_text"), bu["block"], bu["page1"],
            bu["type"], bu["conf"], bu["needs_vision"], bu["reasons"],
            printed_offset, seq, book_meta=book_meta, chapters=chapters,
            math_text=math_text))
    diag = {"page": page1, "multicolumn": is_multi, "needs_vision": needs_vision,
            "reasons": reasons, "blocks": len(blocks)}
    return records, diag


def run_book(book_meta, pages_0based=None):
    """Extract one book. Returns (records, qa). Writes per-book output files.
    Reports honestly and returns ([], err) if the PDF is missing/unreadable."""
    pdf_path = TB.book_pdf_path(book_meta)
    bid = book_meta["book_id"]
    out_dir = os.path.join(BOOKS_OUT, bid)
    os.makedirs(out_dir, exist_ok=True)
    if not os.path.exists(pdf_path):
        return [], {"book_id": bid, "error": f"pdf not found: {pdf_path}"}
    chapters = book_meta.get("chapters") or []
    offset = book_meta.get("printed_offset")
    try:
        pdf = pdfplumber.open(pdf_path)
    except Exception as e:
        return [], {"book_id": bid, "error": f"open failed: {type(e).__name__}: {e}"}

    idxs = pages_0based if pages_0based is not None else range(len(pdf.pages))
    all_records, diags = [], []
    for idx in idxs:
        try:
            recs, diag = process_page(pdf.pages[idx], idx + 1, book_meta, chapters, offset)
        except Exception as e:                 # never let one bad page kill the book
            recs, diag = [], {"page": idx + 1, "multicolumn": False,
                              "needs_vision": True, "reasons": [f"page_error:{e}"],
                              "blocks": 0}
        all_records.extend(recs)
        diags.append(diag)
    pdf.close()

    TB.write_jsonl(os.path.join(out_dir, "chunks_clean.jsonl"), all_records)
    qa = TB.validate_chunks(all_records)
    qa["book_id"] = bid
    qa["book"] = book_meta["book"]
    qa["grade"] = book_meta["grade"]
    qa["source_pdf"] = os.path.basename(pdf_path)
    qa["total_pages_processed"] = len(diags)
    # Honest failure: don't silently write an empty book. If NOTHING was extracted
    # across all pages, the PDF has no readable text layer (scanned, or its content
    # is wrapped in Form XObjects / a malformed structure pdfplumber can't parse).
    if not all_records and diags:
        qa["warning"] = (
            f"0 chunks from {len(diags)} pages: no extractable text layer. The PDF is "
            "likely scanned or form-XObject-wrapped/malformed (pdfplumber sees no "
            "glyphs); it needs OCR or flattening/repair (e.g. pymupdf, or "
            "qpdf/ghostscript/mutool) before ingestion.")
        print(f"[{bid}] WARNING: {qa['warning']}")
    qa["multicolumn_pages"] = [d["page"] for d in diags if d.get("multicolumn")]
    qa["hard_pages"] = [{"page": d["page"], "reasons": d["reasons"]}
                        for d in diags if d.get("needs_vision")]
    qa["chapters_known"] = bool(chapters)
    with open(os.path.join(out_dir, "extraction_report.json"), "w", encoding="utf-8") as f:
        json.dump(qa, f, ensure_ascii=False, indent=2)
    return all_records, qa


def combine_books():
    """Concatenate every per-book chunks_clean.jsonl into the combined file."""
    total = 0
    with open(COMBINED, "w", encoding="utf-8") as out:
        for b in TB.get_books_meta():
            p = os.path.join(BOOKS_OUT, b["book_id"], "chunks_clean.jsonl")
            if not os.path.exists(p):
                continue
            for line in open(p, encoding="utf-8"):
                if line.strip():
                    out.write(line if line.endswith("\n") else line + "\n")
                    total += 1
    return total


def _primary():
    return TB.get_book_meta()


if __name__ == "__main__":
    os.makedirs(BOOKS_OUT, exist_ok=True)
    args = sys.argv[1:]
    only_book = None
    if "--book" in args:
        i = args.index("--book"); only_book = args[i + 1]; del args[i:i + 2]
    mode = args[0] if args else "sample"

    if mode == "all":
        books = ([TB.get_book_meta(book_id=only_book)] if only_book
                 else TB.get_books_meta())
        summary = []
        for bm in books:
            recs, qa = run_book(bm)            # full book
            if qa.get("error"):
                print(f"[{bm['book_id']}] FAILED: {qa['error']}")
                summary.append((bm["book_id"], 0, qa["error"]))
            else:
                print(f"[{bm['book_id']}] pages={qa['total_pages_processed']} "
                      f"chunks={qa['total_chunks']} hard={len(qa['hard_pages'])} "
                      f"chapters_known={qa['chapters_known']}")
                summary.append((bm["book_id"], qa["total_chunks"], None))
        total = combine_books()
        print(f"\ncombined -> {COMBINED}  ({total} chunks)")
        for bid, n, err in summary:
            print(f"  {bid}: {n} chunks" + (f"  ERROR: {err}" if err else ""))
    else:
        bm = TB.get_book_meta(book_id=only_book) if only_book else _primary()
        if mode == "sample":
            pages = list(range(10, 18))
        elif mode == "chapter1":
            pages = list(range(9, 36))
        else:
            pages = [int(x) - 1 for x in args]
        recs, qa = run_book(bm, pages)
        if qa.get("error"):
            print(f"[{bm['book_id']}] FAILED: {qa['error']}")
        else:
            combine_books()
            print(f"[{bm['book_id']}] pages={qa['total_pages_processed']} "
                  f"chunks={qa['total_chunks']} hard={len(qa['hard_pages'])}")
