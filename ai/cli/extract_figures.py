#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Crop figures (graphs, diagrams) out of a text-layer official textbook page and
save them as PNGs the frontend can render inline (![...](/media/figures/...)).

Why this exists: some content is the picture -- a page of 12 parabola graphs
that a student has to read the shape off of, a labeled anatomy diagram, a
circuit schematic -- and no prose description substitutes for actually seeing
it (unlike the شیمی Lewis-structure fix in ocr_chemistry_hardpages.py, where a
one-sentence description was enough). See CONTEXT.md / conversation for the
worked parabola-graph example that motivated this.

How it works (official فیزیک/ریاضی/زیست‌شناسی books have NO embedded raster
images -- diagrams are vector-drawn PDF objects: pdfplumber's .lines/.rects/
.curves):
  1. Collect every line/rect/curve on the page (dropping near-full-width rects,
     which are almost always decorative section boxes, not figures).
  2. Cluster them by proximity (bbox union while any two clusters are within
     `pad` points of each other).
  3. Drop clusters that are too small (stray underlines/dividers) or that
     span nearly the whole page (usually swept up unrelated content -- see
     the known limitation below).
  4. Render the FULL page at high resolution via pypdfium2 and crop to each
     surviving cluster's bbox (converted from PDF points to pixels by the
     render scale). No OCR/vision-model call -- pure geometry + rendering, so
     it costs nothing to re-run.

Known limitation: proximity clustering cannot reliably separate figures that
sit close together with little whitespace between them (the 12-graph exercise
page merges into ONE cluster, not 12) -- validated as still useful (the merged
crop shows the whole exercise correctly), but this is not per-figure precision.
Splitting a dense grid into individual figures would need a further pass
(e.g. detecting the grid structure) -- out of scope here.

Usage:
  python3 -m ai.cli.extract_figures --book riazi_11 --page 25
  python3 -m ai.cli.extract_figures --book riazi_11 --page 25 --out-name parabolas
"""
import argparse, os
import pdfplumber
import pypdfium2 as pdfium

from ai.config import OUTPUT_DIR, get_book_meta, book_pdf_path

FIGURES_DIR = os.path.join(OUTPUT_DIR, "figures")
MIN_W, MIN_H = 40, 40        # drop clusters smaller than this (stray marks)
MAX_AREA_FRAC = 0.97         # drop a cluster that swallowed almost the whole page
WIDE_BOX_FRAC = 0.85         # a rect this wide is a decorative box, not a figure
MERGE_PAD = 15                # points; clusters within this gap get merged
RENDER_SCALE = 2.5


def _candidate_boxes(page):
    """زیست‌شناسی-style books embed real raster images (each with its own exact
    bbox already -- no clustering guesswork needed); ریاضی/فیزیک-style books
    draw figures as vector lines/rects/curves instead. Collect both; whichever
    the page actually has drives the result."""
    W = page.width
    boxes = []
    for img in page.images:
        boxes.append((img["x0"], img["top"], img["x1"], img["bottom"]))
    for l in page.lines:
        boxes.append((l["x0"], l["top"], l["x1"], l["bottom"]))
    for r in page.rects:
        if r["width"] > W * WIDE_BOX_FRAC:
            continue
        boxes.append((r["x0"], r["top"], r["x1"], r["bottom"]))
    for c in page.curves:
        boxes.append((c["x0"], c["top"], c["x1"], c["bottom"]))
    return boxes


def _merge(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _close(a, b, pad=MERGE_PAD):
    return not (a[2] + pad < b[0] or b[2] + pad < a[0]
                or a[3] + pad < b[1] or b[3] + pad < a[1])


def cluster_figures(page):
    """Return a list of (x0, top, x1, bottom) candidate figure bboxes, largest
    first, filtered to a plausible figure size (not a stray mark, not the
    whole page)."""
    boxes = _candidate_boxes(page)
    clusters = []
    for o in boxes:
        clusters.append(o)
        changed = True
        while changed:
            changed = False
            for i in range(len(clusters)):
                for j in range(i + 1, len(clusters)):
                    if _close(clusters[i], clusters[j]):
                        clusters[i] = _merge(clusters[i], clusters[j])
                        clusters.pop(j)
                        changed = True
                        break
                if changed:
                    break
    page_area = page.width * page.height
    out = []
    for c in clusters:
        w, h = c[2] - c[0], c[3] - c[1]
        if w < MIN_W or h < MIN_H:
            continue
        if (w * h) > page_area * MAX_AREA_FRAC:
            continue
        out.append(c)
    return sorted(out, key=lambda c: (c[2] - c[0]) * (c[3] - c[1]), reverse=True)


def extract(book_id, pdf_page_1based, out_name=None, cluster_index=0):
    bm = get_book_meta(book_id=book_id)
    pdf_path = book_pdf_path(bm)

    with pdfplumber.open(pdf_path) as pl:
        page = pl.pages[pdf_page_1based - 1]
        clusters = cluster_figures(page)
    if not clusters:
        print(f"[{book_id}] page {pdf_page_1based}: no figure-sized cluster found")
        return None
    if cluster_index >= len(clusters):
        print(f"[{book_id}] page {pdf_page_1based}: only {len(clusters)} cluster(s), "
              f"index {cluster_index} out of range")
        return None
    bbox = clusters[cluster_index]

    doc = pdfium.PdfDocument(pdf_path)
    bmp = doc[pdf_page_1based - 1].render(scale=RENDER_SCALE)
    pil = bmp.to_pil()
    px = tuple(int(v * RENDER_SCALE) for v in bbox)
    crop = pil.crop(px)

    out_dir = os.path.join(FIGURES_DIR, book_id)
    os.makedirs(out_dir, exist_ok=True)
    name = out_name or f"p{pdf_page_1based}-c{cluster_index}"
    out_path = os.path.join(out_dir, f"{name}.png")
    crop.save(out_path)
    print(f"[{book_id}] page {pdf_page_1based}: cluster {cluster_index}/{len(clusters)} "
          f"({crop.size[0]}x{crop.size[1]}px) -> {out_path}")
    return out_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--page", required=True, type=int, help="pdf page, 1-based")
    ap.add_argument("--cluster-index", type=int, default=0)
    ap.add_argument("--out-name")
    a = ap.parse_args()
    extract(a.book, a.page, a.out_name, a.cluster_index)
