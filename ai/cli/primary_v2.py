#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 offline/CLI entry point (`python3 -m ai.cli.primary_v2`).

Default mode is offline and free: no download, OCR, embedding or model call.
Remote work requires an explicit `--allow-remote --max-requests N`.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from ai.primary.catalog import inspect_catalog, load_catalog
from ai.primary.pages import Page, read_pages_jsonl, scan_book, write_pages_jsonl
from ai.primary.paths import (
    PILOT_CODES, PRIMARY_BOOKS_ROOT, PRIMARY_OUTPUT_ROOT, safe_run_dir,
)
from ai.primary.segment import segment
from ai.primary.units import write_units_jsonl
from ai.primary.visual import (
    BudgetExhausted, RequestBudget, estimate_extraction, review_regions,
    select_ocr_regions,
)
from ai.primary.quality import build_qa, write_qa_json
from ai.primary.index import build_index, verify_build, seal_build

_PAGE_FIELDS = (
    "book_id", "pdf_page", "printed_page", "chapter_id", "lesson_id", "status",
    "reasons", "method", "review_status", "blocks", "title_raw", "title_display",
    "title_search", "source_sha256", "width", "height",
)


def _parse_codes(value: str):
    return [c.strip() for c in str(value).split(",") if c.strip()]


def _page_objects(rows):
    out = []
    for row in rows:
        data = {k: row.get(k) for k in _PAGE_FIELDS if k in row}
        data.setdefault("status", "content")
        data.setdefault("reasons", [])
        data.setdefault("blocks", [])
        data.setdefault("method", "text_pdf")
        data.setdefault("review_status", "auto")
        out.append(Page(**data))
    return out


def _require_remote_flags(args) -> None:
    if getattr(args, "allow_remote", False) and int(getattr(args, "max_requests", 0) or 0) <= 0:
        raise SystemExit("--allow-remote requires --max-requests N (N > 0)")


OCR_PROMPT = """این تصویر یک صفحه از کتاب درسی دبستان است. متن صفحه را کامل و دقیق به زبان اصلی (فارسی/عربی) بنویس.
قواعد:
- فقط متن صفحه را برگردان؛ هیچ توضیح، مقدمه، ترجمه یا علامت‌گذاری markdown اضافه نکن.
- ترتیب خواندن از بالا به پایین و راست به چپ رعایت شود.
- عنوان‌ها، شماره تمرین‌ها (مثل 1-)، شماره صفحه را حفظ کن.
- کسرها را به شکل a/b بنویس (مثلاً 1/2) و ترتیب صورت و مخرج را حفظ کن.
- متن آیات و کلمات را عیناً و بدون تغییر یا ساخت بنویس.
- اگر بخشی ناخواناست همان‌جا بنویس [ناخوانا].
"""


class _RemoteOCRProvider:
    """Server-side OCR adapter over the shared 9Router OCR client.

    Uses the production vision/OCR model (`PRIMARY_OCR_MODEL`, default
    apx/deepseek-v4.1-flash-1214) through ai.rag.clients.ocr_image. Never used
    unless --allow-remote --max-requests N is passed.
    """
    name = "primary-ocr"

    manages_budget = True

    def __init__(self, catalog, budget=None):
        import threading
        self.catalog = catalog or {}
        self.model = os.environ.get("PRIMARY_OCR_MODEL", "apx/deepseek-v4.1-flash-1214")
        self.retries = 0
        self.sends = 0
        self.budget = budget if budget is not None else RequestBudget(0)
        self._stats_lock = threading.Lock()
        self._docs = {}
        self._lock = threading.Lock()

    def _doc(self, book):
        import fitz
        if book.code not in self._docs:
            self._docs[book.code] = fitz.open(book.path)
        return self._docs[book.code]

    def read_region(self, page, region, prompt_version="v1"):
        import base64
        import fitz
        from ai.rag.clients import ocr_image
        code = str(page.book_id).rsplit("_", 1)[-1]
        book = self.catalog.get(code)
        if book is None:
            raise ValueError(f"unknown book for OCR: {page.book_id}")
        bbox = list(region.get("bbox") or [0.0, 0.0, 1.0, 1.0])

        def _render_jpeg(bx):
            with self._lock:
                doc = self._doc(book)
                pg = doc[int(page.pdf_page) - 1]
                w, h = pg.rect.width, pg.rect.height
                x0, y0, x1, y1 = bx
                clip = fitz.Rect(w * max(0.0, x0), h * max(0.0, y0),
                                 w * min(1.0, x1), h * min(1.0, y1))
                if clip.is_empty or clip.width <= 0 or clip.height <= 0:
                    clip = pg.rect
                dpi = int(os.environ.get("PRIMARY_OCR_DPI", "170"))
                pix = pg.get_pixmap(clip=clip, dpi=dpi, colorspace=fitz.csRGB)
                try:
                    jpeg = pix.tobytes("jpeg", jpg_quality=85)
                except TypeError:
                    jpeg = pix.tobytes("jpeg")
                return base64.b64encode(jpeg).decode("ascii")

        def _before_attempt(attempt):
            # Reserve at the lowest actual-send boundary (after cache misses,
            # for every failed attempt, retry, split and half-page call).
            if not self.budget.try_acquire(1):
                raise BudgetExhausted("OCR request budget exhausted")
            with self._stats_lock:
                self.sends += 1
                if attempt > 1:
                    self.retries += 1

        def _ocr(bx):
            b64 = _render_jpeg(bx)
            prompt = OCR_PROMPT + os.environ.get("PRIMARY_OCR_PROMPT_SUFFIX", "")
            return ocr_image(
                b64, prompt, self.model,
                max_tokens=int(os.environ.get("PRIMARY_OCR_MAX_TOKENS", "3500")),
                timeout=int(os.environ.get("PRIMARY_OCR_TIMEOUT", "180")),
                attempts=2,
                before_attempt=_before_attempt,
            )

        page_key = f"{code}:{page.pdf_page}"
        forced = {part.strip() for part in os.environ.get("PRIMARY_OCR_SPLIT_PAGES", "").split(",") if part.strip()}
        is_full_page = (bbox[0] <= 0.05 and bbox[1] <= 0.05 and bbox[2] >= 0.95 and bbox[3] >= 0.95)
        if page_key in forced and is_full_page:
            parts = max(2, int(os.environ.get("PRIMARY_OCR_SPLIT_PARTS", "2")))
            span = (bbox[3] - bbox[1]) / parts
            overlap = 0.02
            texts = []
            part_boxes = []
            for i in range(parts):
                top_y = max(bbox[1], bbox[1] + i * span - (overlap if i > 0 else 0))
                bot_y = min(bbox[3], bbox[1] + (i + 1) * span + (overlap if i < parts - 1 else 0))
                box = [bbox[0], top_y, bbox[2], bot_y]
                part_text = _ocr(box).strip()
                if part_text:
                    texts.append(part_text)
                    part_boxes.append({"bbox": box, "text": part_text})
            return {"text": "\n".join(texts).strip(), "parts": part_boxes,
                    "confidence": 0.9, "model": self.model}
        try:
            text = _ocr(bbox)
            return {"text": text, "confidence": 0.9, "model": self.model,
                    "parts": [{"bbox": list(bbox), "text": text}]}
        except BudgetExhausted:
            raise
        except Exception:
            if not is_full_page:
                raise
            # Long/dense pages can hit the model's output-length cap: retry as
            # two overlapping vertical halves (top then bottom reading order).
            top_box = [bbox[0], bbox[1], bbox[2], 0.53]
            bottom_box = [bbox[0], 0.47, bbox[2], bbox[3]]
            top = _ocr(top_box)
            bottom = _ocr(bottom_box)
            parts = [{"bbox": top_box, "text": top},
                     {"bbox": bottom_box, "text": bottom}]
            return {"text": (top.rstrip() + "\n" + bottom.lstrip()).strip(),
                    "parts": parts, "confidence": 0.9, "model": self.model}


def _remote_provider(catalog=None, budget=None):
    """Return the configured OCR provider; only used with --allow-remote."""
    return _RemoteOCRProvider(catalog, budget=budget)


def cmd_inspect(args) -> int:
    codes = _parse_codes(args.codes) if args.codes else None
    report = inspect_catalog(Path(args.root), codes=codes)
    printable = {k: v for k, v in report.items() if k != "books"}
    printable["book_codes"] = [b["code"] for b in report["books"]]
    if args.json:
        print(json.dumps(printable, ensure_ascii=False, indent=2))
    else:
        print(f"academic_year={report['academic_year']} "
              f"books={report['totals']['books']} pages={report['totals']['pages']} "
              f"pilot={report['pilot']['books']}/{report['pilot']['pages']} "
              f"missing={report['missing_codes']}")
    return 0 if report["content_ready"] else 1


def cmd_scan(args) -> int:
    codes = _parse_codes(args.codes)
    catalog = load_catalog(Path(args.root), codes=codes)
    missing = [c for c in codes if c not in catalog]
    if missing:
        print(f"unknown/missing book codes: {missing}", file=sys.stderr)
        return 1
    out_dir = safe_run_dir("staging", args.run_id, Path(args.out_root))
    maps_dir = Path(args.maps_dir) if args.maps_dir else None

    def _pages():
        for code in codes:
            yield from scan_book(catalog[code], maps_dir=maps_dir)

    count = write_pages_jsonl(_pages(), out_dir / "pages.jsonl")
    summary = {"run_id": args.run_id, "books": len(codes), "pages": count,
               "output": str(out_dir / "pages.jsonl")}
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def _load_run(args):
    out_root = Path(args.out_root)
    staging = safe_run_dir("staging", args.run_id, out_root)
    pages_path = staging / "pages.jsonl"
    if not pages_path.exists():
        raise SystemExit(f"missing pages.jsonl for run {args.run_id}: {pages_path}")
    codes = _parse_codes(args.codes)
    catalog = load_catalog(Path(args.root), codes=codes)
    rows = [r for r in read_pages_jsonl(pages_path)
            if r.get("book_id") in {b.book_id for b in catalog.values()}]
    pages = _page_objects(rows)
    units_by_book = {}
    for code, book in catalog.items():
        book_pages = [p for p in pages if p.book_id == book.book_id]
        units_by_book[code] = (book, book_pages, segment(book_pages, book))
    return out_root, staging, catalog, pages, units_by_book


def cmd_estimate(args) -> int:
    _require_remote_flags(args)
    out_root, staging, catalog, pages, units_by_book = _load_run(args)
    all_units = [u for _, _, units in units_by_book.values() for u in units]
    estimate = estimate_extraction(
        pages, all_units, allow_remote=bool(args.allow_remote),
        max_requests=int(args.max_requests or 0))
    payload = {
        "run_id": args.run_id,
        "books": len(catalog),
        "pages": len(pages),
        "units": len(all_units),
        **estimate.to_dict(),
    }
    staging.mkdir(parents=True, exist_ok=True)
    (staging / "estimate.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in (
        "run_id", "books", "pages", "planned_calls", "provider_calls",
        "input_tokens", "output_tokens", "estimated_seconds")}, ensure_ascii=False))
    return 0


def _cmd_extract_offline(args) -> int:
    """Original offline extract path (tests/zero-cost): figures + pending regions."""
    _require_remote_flags(args)
    out_root, staging, catalog, pages, units_by_book = _load_run(args)
    provider = None
    cache_dir = out_root / "cache" / "ocr"
    all_units, all_figures, all_regions, all_failures = [], [], [], []
    calls = cache_hits = 0
    for code, (book, book_pages, units) in units_by_book.items():
        all_units.extend(units)
        for page in book_pages:
            result = review_regions(page, units, provider=provider, budget=0,
                                    cache_dir=cache_dir)
            calls += result.provider_calls
            cache_hits += result.cache_hits
            all_figures.extend(result.figures)
            all_regions.extend(result.regions)
            all_failures.extend(result.failures)
    write_units_jsonl(all_units, staging / "units.jsonl")
    with open(staging / "figures.jsonl", "w", encoding="utf-8") as fh:
        for fig in all_figures:
            fh.write(json.dumps(fig, ensure_ascii=False) + "\n")
    with open(staging / "ocr_regions.jsonl", "w", encoding="utf-8") as fh:
        for region in all_regions:
            fh.write(json.dumps(region, ensure_ascii=False) + "\n")
    qa = build_qa([b for b, _, _ in units_by_book.values()], pages, all_units,
                  all_figures, ocr_regions=all_regions, failures=all_failures)
    qa["cost"] = {"provider_calls": calls, "cache_hits": cache_hits,
                  "retries": 0, "remote_allowed": bool(args.allow_remote),
                  "provider": "configured" if provider else "offline"}
    write_qa_json(qa, staging / "qa.json")
    print(json.dumps({
        "run_id": args.run_id, "units": len(all_units), "figures": len(all_figures),
        "ocr_regions": len(all_regions), "provider_calls": calls,
        "cache_hits": cache_hits, "qa": str(staging / "qa.json"),
    }, ensure_ascii=False))
    return 0


def _ocr_text_block(text: str, region_bbox=None, parts=None):
    """Build a text block from OCR output.

    OCR text has no real per-line coordinates. Boxes are distributed inside
    the original page/region bbox (or each split part's original-page bbox)
    and explicitly tagged `bbox_provenance="estimated"` so downstream figure
    linking never treats them as real spatial evidence. Split-part boxes are
    already expressed in original page coordinates by the provider.
    """
    lines = [ln.strip() for ln in str(text or "").replace("```", "").splitlines() if ln.strip()]
    if not lines:
        return None
    block_boxes = []
    line_boxes = []
    part_list = []
    for part in (parts or []):
        if not isinstance(part, dict):
            continue
        pb = part.get("bbox")
        ptext = [ln.strip() for ln in str(part.get("text") or "").splitlines() if ln.strip()]
        if isinstance(pb, (list, tuple)) and len(pb) == 4 and ptext:
            part_list.append((list(pb), ptext))
    if not part_list:
        rb = (list(region_bbox)
              if isinstance(region_bbox, (list, tuple)) and len(region_bbox) == 4
              else [0.0, 0.0, 1.0, 1.0])
        part_list = [(rb, lines)]
    for pb, plines in part_list:
        x0, y0, x1, y1 = [float(v) for v in pb]
        x0, x1 = max(0.0, min(x0, x1)), min(1.0, max(x0, x1))
        y0, y1 = max(0.0, min(y0, y1)), min(1.0, max(y0, y1))
        if x1 <= x0 or y1 <= y0:
            x0, y0, x1, y1 = 0.0, 0.0, 1.0, 1.0
        n = len(plines)
        height = max(0.004, min(0.03, (y1 - y0) / max(n, 1)))
        cur = y0
        for line in plines:
            h = height if cur + height <= y1 else max(0.002, y1 - cur)
            box = [x0, cur, x1, cur + h]
            line_boxes.append({"text": line, "bbox": box, "size": 11.0,
                               "bbox_provenance": "estimated"})
            cur += h
        block_boxes.append([x0, y0, x1, max(cur, y0 + height)])
    if not line_boxes:
        return None
    bbox = [min(b[0] for b in block_boxes), min(b[1] for b in block_boxes),
            max(b[2] for b in block_boxes), max(b[3] for b in block_boxes)]
    return {
        "text": "\n".join(lb["text"] for lb in line_boxes),
        "lines": [lb["text"] for lb in line_boxes],
        "kind": "text", "bbox": bbox,
        "column_id": "main", "reading_order": 0, "direction": "rtl",
        "is_heading": False, "font_size": 11.0, "warnings": [], "errors": [],
        "bbox_provenance": "estimated", "bbox_source": "ocr_line_order",
        "source_page_bbox": (list(region_bbox)
                             if isinstance(region_bbox, (list, tuple)) and len(region_bbox) == 4
                             else bbox),
        "line_boxes": line_boxes,
    }

def _apply_ocr_row(row: dict, region: dict, model: str) -> dict:
    from ai.primary.review import structural_page
    updated = dict(row)
    original_blocks = list(row.get("blocks") or [])
    images = [b for b in original_blocks if b.get("kind") == "image"]
    text_block = _ocr_text_block(region.get("ocr_text") or "",
                                 region_bbox=region.get("bbox"),
                                 parts=region.get("ocr_parts"))
    if text_block is None:
        return updated
    text_block["reading_order"] = min(
        [int(b.get("reading_order", 0)) for b in original_blocks] or [0])
    updated["blocks"] = [text_block] + images
    code = str(row.get("book_id") or "").rsplit("_", 1)[-1]
    is_structural = False
    try:
        from ai.primary.review import load_page_map
        is_structural = structural_page(int(row.get("pdf_page") or 0), load_page_map(code))
    except Exception:  # noqa: BLE001
        is_structural = False
    updated["status"] = "structural" if is_structural else "content"
    updated["method"] = "ocr"
    updated["reasons"] = ["ocr_applied"]
    updated["review_status"] = "auto"
    updated["ocr"] = {
        "original_reasons": list(row.get("reasons") or []),
        "original_method": row.get("method"),
        "region_id": region.get("region_id"),
        "model": model,
        "confidence": region.get("confidence"),
        "prompt_version": region.get("prompt_version"),
    }
    return updated


def _atomic_write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def _merge_by(existing, updated, key_fn):
    """Merge updated rows by stable key, preserving untouched rows/order."""
    updated_map = {}
    for row in updated:
        key = key_fn(row)
        if key in updated_map:
            raise ValueError(f"duplicate key during extract merge: {key!r}")
        updated_map[key] = row
    out = []
    seen = set()
    for row in existing:
        key = key_fn(row)
        if key in seen:
            raise ValueError(f"duplicate existing key: {key!r}")
        seen.add(key)
        out.append(updated_map.get(key, row))
    for row in updated:
        key = key_fn(row)
        if key not in seen:
            out.append(row)
            seen.add(key)
    return out


def _cmd_extract_remote(args, catalog, provider) -> int:
    """OCR-backed extract: transcribe review pages, replace their text layer,
    re-segment, bind figures and write the QA report."""
    out_root = Path(args.out_root)
    staging = safe_run_dir("staging", args.run_id, out_root)
    pages_path = staging / "pages.jsonl"
    selected_ids = {b.book_id for b in catalog.values()}
    all_existing_rows = read_pages_jsonl(pages_path)
    # Processing is limited to selected books, but existing records of every
    # other book in the same run are preserved and merged back on save.
    rows = [r for r in all_existing_rows if r.get("book_id") in selected_ids]
    pre_ocr = staging / "pages_pre_ocr.jsonl"
    if not pre_ocr.exists():
        _atomic_write_jsonl(pre_ocr, all_existing_rows)
    cache_dir = out_root / "cache" / "ocr"
    budget_total = int(args.max_requests or 0)
    # One shared atomic budget for the whole run (all workers, retries,
    # splits, half-page fallbacks and figure calls).
    shared_budget = RequestBudget(budget_total)
    try:
        provider.budget = shared_budget
    except Exception:  # noqa: BLE001
        pass
    sends_before = int(getattr(provider, "sends", 0))
    retries_before = int(getattr(provider, "retries", 0))
    cache_hits = 0
    all_regions = []
    all_failures = []
    pages_ocr_applied = 0
    pending = []
    for idx, row in enumerate(rows):
        page = _page_objects([row])[0]
        if select_ocr_regions(page, []):
            pending.append((idx, row, page))
    # Even cached pages need checking; budget is enforced atomically at send
    # time, so all pending pages may be visited but sends stop exactly at 0.
    to_run = pending
    concurrency = max(1, int(os.environ.get("PRIMARY_OCR_CONCURRENCY", "4")))

    def _run_one(item):
        idx, row, page = item
        result = review_regions(page, [], provider=provider, budget=0,
                                cache_dir=cache_dir)
        return idx, row, result

    from concurrent.futures import ThreadPoolExecutor
    results = []
    if to_run:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            for item in pool.map(_run_one, to_run):
                results.append(item)
    pending_after = 0
    for idx, row, result in results:
        cache_hits += result.cache_hits
        all_failures.extend(result.failures)
        all_regions.extend(result.regions)
        ok_regions = [r for r in result.regions
                      if r.get("status") == "ok" and (r.get("ocr_text") or "").strip()]
        if ok_regions:
            rows[idx] = _apply_ocr_row(row, ok_regions[0], provider.model)
            pages_ocr_applied += 1
        pending_after += sum(1 for r in result.regions if r.get("status") == "pending")
    calls = max(shared_budget.spent,
                int(getattr(provider, "sends", 0)) - sends_before)
    retries = max(0, int(getattr(provider, "retries", 0)) - retries_before)
    complete = pending_after == 0 and not all_failures and not any(
        r.get("status") != "ok" for r in all_regions)
    merged_pages = _merge_by(all_existing_rows, rows,
                             lambda r: (r.get("book_id"), int(r.get("pdf_page") or 0)))
    _atomic_write_jsonl(pages_path, merged_pages)
    rows = [r for r in merged_pages if r.get("book_id") in selected_ids]
    pages = _page_objects(rows)
    units_by_book = {}
    all_units = []
    for code, book in catalog.items():
        book_pages = [p for p in pages if p.book_id == book.book_id]
        units = segment(book_pages, book)
        units_by_book[code] = (book, book_pages, units)
        all_units.extend(units)
    seen_region_ids = {r.get("region_id") for r in all_regions}
    all_figures = []
    for code, (book, book_pages, units) in units_by_book.items():
        for page in book_pages:
            result = review_regions(page, units, provider=None, budget=0,
                                    cache_dir=cache_dir)
            all_figures.extend(result.figures)
            for region in result.regions:
                if region.get("region_id") not in seen_region_ids:
                    all_regions.append(region)
                    seen_region_ids.add(region.get("region_id"))
            all_failures.extend(result.failures)
    old_units = _read_jsonl(staging / "units.jsonl")
    merged_units = [u for u in old_units if u.get("book_id") not in selected_ids] + all_units
    write_units_jsonl(merged_units, staging / "units.jsonl")
    old_figs = _read_jsonl(staging / "figures.jsonl")
    merged_figs = [f for f in old_figs if f.get("book_id") not in selected_ids] + all_figures
    _atomic_write_jsonl(staging / "figures.jsonl", merged_figs)
    old_regions = _read_jsonl(staging / "ocr_regions.jsonl")
    merged_regions = [x for x in old_regions if x.get("book_id") not in selected_ids] + all_regions
    _atomic_write_jsonl(staging / "ocr_regions.jsonl", merged_regions)
    old_failures = _read_jsonl(staging / "failures.jsonl")
    merged_failures = [x for x in old_failures if x.get("book_id") not in selected_ids] + all_failures
    _atomic_write_jsonl(staging / "failures.jsonl", merged_failures)
    # QA is computed over the merged complete run, not only the selected books.
    from types import SimpleNamespace
    by_book_expected = {}
    try:
        prev_qa = json.loads((staging / "qa.json").read_text(encoding="utf-8"))
        for bid, info in ((prev_qa.get("coverage") or {}).get("books") or {}).items():
            by_book_expected[bid] = int(info.get("expected_pages") or 0)
    except Exception:  # noqa: BLE001
        pass
    for r in merged_pages:
        bid = r.get("book_id")
        by_book_expected[bid] = max(by_book_expected.get(bid, 0), int(r.get("pdf_page") or 0))
    qa_books = [SimpleNamespace(book_id=bid, pages=pages_n)
                for bid, pages_n in sorted(by_book_expected.items())]
    qa_pages = _page_objects(merged_pages)
    qa = build_qa(qa_books, qa_pages, merged_units,
                  merged_figs, ocr_regions=merged_regions, failures=merged_failures)
    qa["cost"] = {"provider_calls": calls, "cache_hits": cache_hits,
                  "retries": retries, "remote_allowed": True,
                  "provider": provider.name, "model": provider.model,
                  "pages_ocr_applied": pages_ocr_applied,
                  "budget": budget_total, "budget_spent": shared_budget.spent,
                  "pending_regions": pending_after, "complete": complete}
    qa["pending"] = {"count": pending_after,
                     "items": [r for r in all_regions if r.get("status") == "pending"]}
    write_qa_json(qa, staging / "qa.json")
    print(json.dumps({
        "run_id": args.run_id, "units": len(all_units), "figures": len(all_figures),
        "ocr_regions": len(all_regions), "pages_ocr_applied": pages_ocr_applied,
        "provider_calls": calls, "retries": retries, "cache_hits": cache_hits,
        "budget": budget_total, "pending_regions": pending_after,
        "complete": complete, "qa": str(staging / "qa.json"),
    }, ensure_ascii=False))
    return 0 if complete else 2


def cmd_extract(args) -> int:
    _require_remote_flags(args)
    out_root = Path(args.out_root)
    staging = safe_run_dir("staging", args.run_id, out_root)
    pages_path = staging / "pages.jsonl"
    if not pages_path.exists():
        raise SystemExit(f"missing pages.jsonl for run {args.run_id}: {pages_path}")
    if not args.allow_remote:
        return _cmd_extract_offline(args)
    codes = _parse_codes(args.codes)
    catalog = load_catalog(Path(args.root), codes=codes)
    provider = _remote_provider(catalog, budget=RequestBudget(0))
    return _cmd_extract_remote(args, catalog, provider)


class _OfflineCacheOnlyEmbedder:
    """Embedder used without --allow-remote: only pre-cached vectors succeed."""
    def __init__(self, model="bge-m3", dimension=1024):
        self.model = model
        self.dimension = dimension

    def embed(self, texts):
        raise RuntimeError(
            "embedding cache miss and remote embedding disabled; "
            "pass --allow-remote --max-requests N")


class _RemoteEmbedder:
    """Adapter over the existing shared embedding client (BGE-M3)."""
    def __init__(self, model="bge-m3", dimension=1024, max_requests=100000):
        self.model = model
        self.dimension = dimension
        self.max_requests = max_requests
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        if self.calls > self.max_requests:
            raise RuntimeError("embedding request budget exhausted")
        from ai.rag.clients import embed_texts
        return embed_texts(list(texts), batch=len(texts))


def _read_jsonl(path: Path):
    rows = []
    if path.exists():
        # split on "\n" ONLY: OCR text can contain U+2028/U+2029 which
        # str.splitlines() would treat as record breaks.
        for line in path.read_text(encoding="utf-8").split("\n"):
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _project_root(args):
    return Path(getattr(args, "project_root", None) or Path(__file__).resolve().parents[2])


def _ensure_figure_assets(figures, catalog, staging: Path) -> int:
    """Render approved referenced figure regions into staging/figures_assets/*.png."""
    import fitz
    assets_dir = staging / "figures_assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    docs = {}
    created = 0
    for fig in figures:
        fid = fig.get("figure_id")
        if not fid or not fig.get("unit_ids"):
            continue
        if fig.get("review_status") == "needs_review":
            continue
        target = assets_dir / f"{fid}.png"
        if target.exists() and target.stat().st_size > 0:
            continue
        code = str(fig.get("book_id") or "").rsplit("_", 1)[-1]
        book = catalog.get(code)
        if book is None:
            continue
        bbox = fig.get("bbox") or [0.0, 0.0, 1.0, 1.0]
        try:
            if code not in docs:
                docs[code] = fitz.open(book.path)
            pg = docs[code][int(fig.get("pdf_page") or 1) - 1]
            w, h = pg.rect.width, pg.rect.height
            clip = fitz.Rect(w * max(0.0, float(bbox[0])), h * max(0.0, float(bbox[1])),
                             w * min(1.0, float(bbox[2])), h * min(1.0, float(bbox[3])))
            if clip.is_empty or clip.width < 2 or clip.height < 2:
                continue
            pix = pg.get_pixmap(clip=clip, dpi=140, colorspace=fitz.csRGB)
            pix.save(str(target))
            created += 1
        except Exception:  # noqa: BLE001 -- one bad crop must not stop the build
            continue
    for doc in docs.values():
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass
    return created


def cmd_build(args) -> int:
    _require_remote_flags(args)
    out_root, staging, catalog, pages, units_by_book = _load_run(args)
    staged_units = _read_jsonl(staging / "units.jsonl")
    if staged_units:
        units = staged_units
    else:
        units = [u for _, _, us in units_by_book.values() for u in us]
    figures_path = staging / "figures.jsonl"
    if not figures_path.exists():
        figures_path = staging / "figures" / "figures.jsonl"
    figures = _read_jsonl(figures_path)
    assets_created = _ensure_figure_assets(figures, catalog, staging)
    if assets_created:
        print(json.dumps({"figure_assets_created": assets_created}, ensure_ascii=False))
    qa_path = staging / "qa.json"
    qa = json.loads(qa_path.read_text(encoding="utf-8")) if qa_path.exists() else None
    model = args.embed_model or "bge-m3"
    dimension = int(args.embed_dim or 1024)
    if args.allow_remote:
        embedder = _RemoteEmbedder(model=model, dimension=dimension,
                                   max_requests=int(args.max_requests))
    else:
        embedder = _OfflineCacheOnlyEmbedder(model=model, dimension=dimension)
    target = staging / "build"
    report = build_index(
        units, target, embedder, figures=figures, pages=pages,
        catalog=[b.to_dict() for b in catalog.values()], qa=qa,
        figure_assets_dir=staging / "figures_assets",
        cache_dir=out_root / "cache" / "embeddings",
        batch_size=int(args.batch_size or 64))
    payload = {**report.to_dict(), "run_id": args.run_id}
    (staging / "build_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"run_id": args.run_id, "build_id": report.build_id,
                      "target": str(target), "units": report.units,
                      "embedded": report.embedded, "embed_calls": report.embed_calls},
                     ensure_ascii=False))
    return 0


def _find_build_target(args, out_root: Path, staging: Path) -> Path:
    candidate = staging / "build"
    if candidate.is_dir():
        return candidate
    # if already sealed, verify the release directory named by --run-id
    release_candidate = out_root / "releases" / args.run_id
    if release_candidate.is_dir():
        return release_candidate
    raise SystemExit(f"no build found for run {args.run_id}")


def cmd_verify(args) -> int:
    out_root = Path(args.out_root)
    staging = safe_run_dir("staging", args.run_id, out_root)
    target = _find_build_target(args, out_root, staging)
    result = verify_build(target)
    print(json.dumps({"run_id": args.run_id, "target": str(target), **result},
                     ensure_ascii=False))
    return 0 if result["ok"] else 1


def cmd_seal(args) -> int:
    out_root = Path(args.out_root)
    staging = safe_run_dir("staging", args.run_id, out_root)
    target = staging / "build"
    if not target.is_dir():
        raise SystemExit(f"no staging build for run {args.run_id}")
    release_id = seal_build(target, out_root / "releases")
    print(json.dumps({"run_id": args.run_id, "release_id": release_id,
                      "path": str(out_root / "releases" / release_id)},
                     ensure_ascii=False))
    return 0

def _add_extract_common(p):
    p.add_argument("--codes", default="306,405,503,607")
    p.add_argument("--run-id", required=True)
    p.add_argument("--root", default=str(PRIMARY_BOOKS_ROOT))
    p.add_argument("--out-root", default=str(PRIMARY_OUTPUT_ROOT))
    p.add_argument("--allow-remote", action="store_true")
    p.add_argument("--max-requests", type=int, default=0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="primary_v2")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="validate the primary textbook catalog")
    p.add_argument("--codes", default="306,405,503,607")
    p.add_argument("--root", default=str(PRIMARY_BOOKS_ROOT))
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("scan", help="page ledger scan for selected books")
    p.add_argument("--codes", default="306,405,503,607")
    p.add_argument("--run-id", required=True)
    p.add_argument("--root", default=str(PRIMARY_BOOKS_ROOT))
    p.add_argument("--out-root", default=str(PRIMARY_OUTPUT_ROOT))
    p.add_argument("--maps-dir", default=None)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("estimate", help="plan OCR/embedding cost without provider calls")
    _add_extract_common(p)
    p.set_defaults(func=cmd_estimate)

    p = sub.add_parser("extract", help="bind figures, selective OCR and QA report")
    _add_extract_common(p)
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("build", help="build isolated SQLite + Chroma index")
    _add_extract_common(p)
    p.add_argument("--embed-model", default="bge-m3")
    p.add_argument("--embed-dim", type=int, default=1024)
    p.add_argument("--batch-size", type=int, default=64)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("verify", help="verify a staging build")
    p.add_argument("--run-id", required=True)
    p.add_argument("--out-root", default=str(PRIMARY_OUTPUT_ROOT))
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("seal", help="atomically seal a verified build into releases/")
    p.add_argument("--run-id", required=True)
    p.add_argument("--out-root", default=str(PRIMARY_OUTPUT_ROOT))
    p.set_defaults(func=cmd_seal)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
