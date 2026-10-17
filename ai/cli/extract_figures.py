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

# ---- batch-mode-only filters (single-page CLI use stays permissive; the
# operator eyeballs the result). Proximity clustering cannot tell "one
# diagram" from "a table + a diagram + a paragraph that happen to sit close
# together" -- both produce one big cluster. Measured on real pages: a mixed
# prose/table cluster has 90-130 "real words" inside it (physics_11 p39,
# the transistor-page table); a genuine graph/diagram cluster has <30 (axis
# labels + a short caption -- riazi_11 p25's parabola page). See the
# conversation / CONTEXT.md for the worked comparison that set this number.
BATCH_MIN_W, BATCH_MIN_H = 80, 80   # drop small decorative icons (bullets, glyphs)
# a legitimate dense figure grid (riazi_11 p25's 12-parabola exercise page)
# spans ~0.51 of the page -- the real-word filter below is what actually
# catches mixed prose/table content, so this only needs to block clusters
# that swallowed almost the whole page.
BATCH_MAX_AREA_FRAC = 0.65
BATCH_MAX_REAL_WORDS = 40           # drop clusters that are mostly prose/table, not a figure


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


def _real_word_count(page, box, pad=2):
    """Count words inside `box` that look like actual prose/table cells, not
    axis-label rendering artifacts (PDF renderers often emit each duplicated
    tick-label glyph as its own short all-repeated-char "word", e.g. "xx",
    "yyy", "fff" -- those are dropped so a graph's axis labels don't get
    mistaken for a paragraph)."""
    x0, top, x1, bottom = box
    n = 0
    for w in page.extract_words():
        if not (x0 - pad <= w["x0"] and w["x1"] <= x1 + pad
                and top - pad <= w["top"] and w["bottom"] <= bottom + pad):
            continue
        text = w["text"]
        if len(text) >= 3 and len(set(text)) > 1:
            n += 1
    return n


def batch_qualifying_cluster(page):
    """Pick the single most plausible figure on `page` for unattended batch
    extraction (tighter thresholds than the interactive CLI -- see the
    BATCH_* constants). Returns a bbox or None. Largest-first, first cluster
    to pass every filter wins."""
    for c in cluster_figures(page):
        w, h = c[2] - c[0], c[3] - c[1]
        if w < BATCH_MIN_W or h < BATCH_MIN_H:
            continue
        page_area = page.width * page.height
        if (w * h) > page_area * BATCH_MAX_AREA_FRAC:
            continue
        if _real_word_count(page, c) > BATCH_MAX_REAL_WORDS:
            continue
        return c
    return None


# Raster mode (--raster): geography and history books carry maps and photos
# as embedded images, which the vector clustering above never sees. A page's
# largest image wins, between a decorative icon and a full-page background.
RASTER_MIN_AREA_FRAC = 0.06
RASTER_MAX_AREA_FRAC = 0.85


def raster_qualifying_box(page):
    """Largest embedded image on `page` sized like a map or photo, or None."""
    page_area = page.width * page.height
    best, best_area = None, 0.0
    for im in page.images:
        x0, top = max(im["x0"], 0), max(im["top"], 0)
        x1, bottom = min(im["x1"], page.width), min(im["bottom"], page.height)
        area = max(x1 - x0, 0) * max(bottom - top, 0)
        if RASTER_MIN_AREA_FRAC * page_area <= area <= RASTER_MAX_AREA_FRAC * page_area \
                and area > best_area:
            best, best_area = (x0, top, x1, bottom), area
    return best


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


def run_batch(book_id, raster=False):
    """Unattended pass over every page of `book_id`: extract at most one
    (the best-qualifying) figure per page, using the stricter BATCH_*
    filters. Returns [{"pdf_page": int, "path": "<book_id>/pN.png"}, ...] --
    page_start in chunks_clean.jsonl is the raw PDF page number (verified
    against the riazi_11 p25 parabola proof-of-concept), so callers can map
    straight from pdf_page to chunk.page_start with no offset math."""
    bm = get_book_meta(book_id=book_id)
    pdf_path = book_pdf_path(bm)
    candidates = []
    with pdfplumber.open(pdf_path) as pl:
        n_pages = len(pl.pages)
        for page in pl.pages:
            bbox = raster_qualifying_box(page) if raster else batch_qualifying_cluster(page)
            if bbox is not None:
                candidates.append((page.page_number, bbox))
    if not candidates:
        print(f"[{book_id}] batch: 0/{n_pages} pages qualified")
        return []

    doc = pdfium.PdfDocument(pdf_path)
    out_dir = os.path.join(FIGURES_DIR, book_id)
    os.makedirs(out_dir, exist_ok=True)
    results = []
    for pdf_page, bbox in candidates:
        bmp = doc[pdf_page - 1].render(scale=RENDER_SCALE)
        pil = bmp.to_pil()
        px = tuple(int(v * RENDER_SCALE) for v in bbox)
        crop = pil.crop(px)
        name = f"p{pdf_page}"
        out_path = os.path.join(out_dir, f"{name}.png")
        crop.save(out_path)
        results.append({"pdf_page": pdf_page, "path": f"{book_id}/{name}.png"})
    print(f"[{book_id}] batch: {len(results)}/{n_pages} pages qualified -> {out_dir}")
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--page", type=int, help="pdf page, 1-based")
    ap.add_argument("--batch", action="store_true",
                    help="unattended pass over every page (stricter filters)")
    ap.add_argument("--raster", action="store_true",
                    help="with --batch: crop embedded maps/photos instead of vector figures")
    ap.add_argument("--cluster-index", type=int, default=0)
    ap.add_argument("--out-name")
    a = ap.parse_args()
    if a.batch:
        run_batch(a.book, raster=a.raster)
    else:
        if a.page is None:
            ap.error("--page is required unless --batch is set")
        extract(a.book, a.page, a.out_name, a.cluster_index)
