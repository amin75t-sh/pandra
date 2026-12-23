#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 offline/CLI entry point (`python3 -m ai.cli.primary_v2`).

Default mode is offline and free: no download, OCR, embedding or model call.
Remote work requires an explicit `--allow-remote --max-requests N`.
"""
import argparse
import json
import sys
from pathlib import Path

from ai.primary.catalog import inspect_catalog, load_catalog
from ai.primary.pages import Page, read_pages_jsonl, scan_book, write_pages_jsonl
from ai.primary.paths import (
    PILOT_CODES, PRIMARY_BOOKS_ROOT, PRIMARY_OUTPUT_ROOT, safe_run_dir,
)
from ai.primary.segment import segment
from ai.primary.units import write_units_jsonl
from ai.primary.visual import estimate_extraction, review_regions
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


def _remote_provider():
    """Return a paid vision/OCR provider only if one is configured; else None.

    This offline implementation has no provider credentials and never makes a
    network call by itself; a deployment can inject one here.
    """
    return None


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


def cmd_extract(args) -> int:
    _require_remote_flags(args)
    out_root, staging, catalog, pages, units_by_book = _load_run(args)
    provider = _remote_provider() if args.allow_remote else None
    budget_total = int(args.max_requests or 0) if args.allow_remote and provider else 0
    cache_dir = out_root / "cache" / "ocr"
    all_units = []
    all_figures = []
    all_regions = []
    all_failures = []
    calls = 0
    cache_hits = 0
    for code, (book, book_pages, units) in units_by_book.items():
        all_units.extend(units)
        for page in book_pages:
            remaining = max(0, budget_total - calls)
            result = review_regions(page, units, provider=provider, budget=remaining,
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
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _project_root(args):
    return Path(getattr(args, "project_root", None) or Path(__file__).resolve().parents[2])


def cmd_build(args) -> int:
    _require_remote_flags(args)
    out_root, staging, catalog, pages, units_by_book = _load_run(args)
    units = [u for _, _, us in units_by_book.values() for u in us]
    figures_path = staging / "figures.jsonl"
    if not figures_path.exists():
        figures_path = staging / "figures" / "figures.jsonl"
    figures = _read_jsonl(figures_path)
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
