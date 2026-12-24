#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Selective, resumable audit/plan/apply helpers for Primary V2 repair.

The audit is read-only over a build directory and produces machine-readable
per-book before/after metrics, an item-level repair plan and a remaining-review
queue. Apply is intentionally limited to explicitly allowed, deterministic
operations; OCR/embedding/paid work is never performed here.
"""
import csv
import hashlib
import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from ai.primary.quality import detect_text_noise

_PERSIAN_RE = None


def _read_jsonl(path: Path) -> List[Dict]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def _load_map(maps_dir: Optional[Path], code: str) -> Dict:
    if not maps_dir:
        return {}
    p = Path(maps_dir) / f"{code}.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _outside_structural(page: Dict, pmap: Dict) -> bool:
    if page.get("status") != "structural":
        return False
    segs = pmap.get("segments") or []
    if not segs:
        return False
    pdf = int(page.get("pdf_page") or 0)
    inside = any(int(s.get("from_pdf", 0)) <= pdf <= int(s.get("to_pdf", 0)) for s in segs)
    return not inside


def audit_build(build_dir: Path, *, maps_dir: Optional[Path] = None) -> Dict:
    build_dir = Path(build_dir)
    pages = _read_jsonl(build_dir / "pages.jsonl")
    units = _read_jsonl(build_dir / "units.jsonl")
    figures = _read_jsonl(build_dir / "figures" / "figures.jsonl") \
        if (build_dir / "figures" / "figures.jsonl").exists() else \
        _read_jsonl(build_dir / "figures.jsonl")
    manifest = json.loads((build_dir / "release.json").read_text(encoding="utf-8"))
    qa = json.loads((build_dir / "qa.json").read_text(encoding="utf-8")) \
        if (build_dir / "qa.json").exists() else {}
    books = list(manifest.get("books") or sorted({p.get("book_id") for p in pages}))
    by_book_pages = defaultdict(list)
    by_book_units = defaultdict(list)
    by_book_figs = defaultdict(list)
    for p in pages:
        by_book_pages[p.get("book_id")].append(p)
    for u in units:
        by_book_units[u.get("book_id")].append(u)
    for f in figures:
        by_book_figs[f.get("book_id")].append(f)

    out = {}
    for bid in books:
        code = str(bid).rsplit("_", 1)[-1]
        pmap = _load_map(maps_dir, code)
        bpages = by_book_pages.get(bid, [])
        bunits = by_book_units.get(bid, [])
        bfigs = by_book_figs.get(bid, [])
        children = [u for u in bunits if u.get("kind") != "section"]
        parents = [u for u in bunits if u.get("kind") == "section"]
        bad_text = 0
        unreadable = 0
        for u in children:
            txt = str(u.get("raw_text") or "")
            stxt = str(u.get("search_text") or "")
            if "\ufffd" in txt or "\ufffd" in stxt:
                bad_text += 1
            if "[ناخوانا]" in txt or "[ناخوانا]" in stxt:
                unreadable += 1
        no_fig = [u for u in children if u.get("requires_visual")
                  and not (u.get("figure_ids") or [])]
        ex_counts = Counter(str(u.get("exercise_no")) for u in children
                            if u.get("exercise_no"))
        dup_ex = sum(c - 1 for c in ex_counts.values() if c > 1)
        fig_ids = {f.get("figure_id") for f in bfigs}
        broken_fig = sum(1 for u in children for fid in (u.get("figure_ids") or [])
                         if fid not in fig_ids)
        unassigned_content = sum(1 for f in bfigs if not (f.get("unit_ids") or [])
                                 and f.get("review_status") != "needs_review")
        statuses = Counter(str(p.get("status") or "") for p in bpages)
        struct_outside = sum(1 for p in bpages if _outside_structural(p, pmap))
        structured_pages = sum(1 for p in bpages if p.get("chapter_id") or p.get("lesson_id"))
        structured_units = sum(1 for u in bunits if u.get("chapter_id") or u.get("lesson_id"))
        out[bid] = {
            "code": code, "book_id": bid, "pages": len(bpages),
            "content_pages": statuses.get("content", 0),
            "structural_pages": statuses.get("structural", 0),
            "blank_pages": statuses.get("blank", 0),
            "review_pages": statuses.get("review", 0) + statuses.get("error", 0),
            "structural_outside_range": struct_outside,
            "children": len(children), "parents": len(parents), "units": len(bunits),
            "figures": len(bfigs),
            "figure_assets": sum(1 for _ in (build_dir / "figures").glob("*.png"))
            if (build_dir / "figures").exists() else 0,
            "corrupt_text_units": bad_text, "unreadable_tag_units": unreadable,
            "requires_visual_without_figure": len(no_fig),
            "broken_figure_links": broken_fig,
            "unassigned_content_figures": unassigned_content,
            "duplicate_exercise_warnings": dup_ex,
            "structured_pages": structured_pages,
            "structured_units": structured_units,
        }
    return {"build_id": manifest.get("release_id"), "books": out,
            "totals": {
                "books": len(out),
                "pages": sum(v["pages"] for v in out.values()),
                "children": sum(v["children"] for v in out.values()),
                "corrupt_text_units": sum(v["corrupt_text_units"] for v in out.values()),
                "structural_outside_range": sum(v["structural_outside_range"] for v in out.values()),
                "requires_visual_without_figure": sum(
                    v["requires_visual_without_figure"] for v in out.values()),
            }}


def build_plan(build_dir: Path, baseline_audit: Dict, *,
               maps_dir: Optional[Path] = None) -> List[Dict]:
    build_dir = Path(build_dir)
    pages = _read_jsonl(build_dir / "pages.jsonl")
    units = _read_jsonl(build_dir / "units.jsonl")
    figures = _read_jsonl(build_dir / "figures" / "figures.jsonl") \
        if (build_dir / "figures" / "figures.jsonl").exists() else \
        _read_jsonl(build_dir / "figures.jsonl")
    units_by_page = defaultdict(list)
    for u in units:
        for sp in (u.get("spans") or []):
            units_by_page[(u.get("book_id"), int(sp.get("pdf_page") or 0))].append(u)
        if u.get("pdf_page"):
            units_by_page[(u.get("book_id"), int(u.get("pdf_page") or 0))].append(u)
    plan: List[Dict] = []
    seen = set()

    def add(key, **row):
        if key in seen:
            return
        seen.add(key)
        plan.append({"key": "|".join(str(x) for x in key), **row})

    for p in pages:
        bid = p.get("book_id")
        code = str(bid).rsplit("_", 1)[-1]
        pmap = _load_map(maps_dir, code)
        pdf = int(p.get("pdf_page") or 0)
        if _outside_structural(p, pmap):
            kids = sorted({u.get("unit_id") for u in units_by_page.get((bid, pdf), [])
                           if u.get("unit_id")})
            add(("struct_outside", bid, pdf), book_id=bid, code=code, pdf_page=pdf,
                printed_page=p.get("printed_page"), unit_ids=kids, figure_ids=[],
                issue="structural_outside_printed_range",
                evidence="page marked structural only because outside map segments",
                action="restore_content_or_review_page",
                dependency="page map + bounded re-segmentation of this page range",
                acceptance="content retained; no guessed printed page; review if ambiguous",
                cost="offline deterministic; embedding reuse only if text matches cache",
                priority="1")
        status = p.get("status")
        if status in ("review", "error"):
            add(("page_review", bid, pdf), book_id=bid, code=code, pdf_page=pdf,
                printed_page=p.get("printed_page"), unit_ids=[], figure_ids=[],
                issue=f"page_status_{status}", evidence=";".join(p.get("reasons") or []),
                action="selective_ocr_or_manual_review", dependency="approved OCR/manual",
                acceptance="resolved text verified against PDF", cost="requires approval",
                priority="1")
        blocks = p.get("blocks") or []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            txt = str(b.get("text") or "")
            if "\ufffd" in txt or "[ناخوانا]" in txt:
                add(("page_text", bid, pdf), book_id=bid, code=code, pdf_page=pdf,
                    printed_page=p.get("printed_page"), unit_ids=[], figure_ids=[],
                    issue="corrupt_or_unreadable_text",
                    evidence="replacement/unreadable marker in page text",
                    action="selective_ocr_or_source_text_check",
                    dependency="approved OCR or manual verification",
                    acceptance="same verse/fraction/digits verified against PDF",
                    cost="requires approval", priority="1")
                break
    for u in units:
        if u.get("kind") == "section":
            continue
        txt = str(u.get("raw_text") or "") + " " + str(u.get("search_text") or "")
        if "\ufffd" in txt or "[ناخوانا]" in txt:
            sp = (u.get("spans") or [{}])[0]
            add(("unit_text", u.get("book_id"), u.get("unit_id")),
                book_id=u.get("book_id"), code=str(u.get("book_id")).rsplit("_", 1)[-1],
                pdf_page=int(sp.get("pdf_page") or u.get("pdf_page") or 0),
                printed_page=sp.get("printed_page", u.get("printed_page")),
                unit_ids=[u.get("unit_id")], figure_ids=list(u.get("figure_ids") or []),
                issue="corrupt_text_unit", evidence="U+FFFD or [ناخوانا] in unit/index text",
                action="repair unit text and re-embed only changed text",
                dependency="approved OCR/source check + embedding if text changes",
                acceptance="verse/fraction/label verified; no blind glyph stripping",
                cost="requires approval", priority="1")
        if u.get("requires_visual") and not (u.get("figure_ids") or []):
            add(("vis_missing", u.get("book_id"), u.get("unit_id")),
                book_id=u.get("book_id"), code=str(u.get("book_id")).rsplit("_", 1)[-1],
                pdf_page=int(u.get("pdf_page") or 0),
                printed_page=u.get("printed_page"), unit_ids=[u.get("unit_id")],
                figure_ids=[], issue="requires_visual_without_figure",
                evidence="visual keyword flag and no linked figure",
                action="review visual need; crop/link only with real evidence",
                dependency="manual/layout verification; no synthetic OCR bbox linking",
                acceptance="required figure linked or flag false-positive documented",
                cost="offline layout check; crop only if needed", priority="2")
    figure_by_page = defaultdict(list)
    for f in figures:
        figure_by_page[(f.get("book_id"), int(f.get("pdf_page") or 0))].append(f)
        if not (f.get("unit_ids") or []):
            prov = f.get("review_status") == "needs_review"
            add(("fig_unassigned", f.get("book_id"), f.get("figure_id")),
                book_id=f.get("book_id"), code=str(f.get("book_id")).rsplit("_", 1)[-1],
                pdf_page=int(f.get("pdf_page") or 0), printed_page=f.get("printed_page"),
                unit_ids=[], figure_ids=[f.get("figure_id")],
                issue="figure_unassigned",
                evidence=f.get("review_reason") or ("decorative/unassigned" if prov else ""),
                action="classify decorative vs required; link only with explicit evidence",
                dependency="manual review", acceptance="no random linking",
                cost="review", priority="2" if prov else "1")
    return plan


def write_plan(plan: Iterable[Dict], path: Path) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    n = 0
    with open(tmp, "w", encoding="utf-8") as fh:
        for row in plan:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    os.replace(tmp, path)
    return n


def snapshot_hashes(build_dir: Path) -> Dict:
    build_dir = Path(build_dir)
    out = {}
    for name in ("release.json", "qa.json", "catalog.json", "pages.jsonl",
                 "units.jsonl", "figures/figures.jsonl", "context.sqlite3"):
        p = build_dir / name
        if p.exists():
            out[name] = {"sha256": _sha256(p), "bytes": p.stat().st_size}
    out["figure_png_count"] = sum(1 for _ in (build_dir / "figures").glob("*.png"))
    return {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "files": out}


def books_before_after(before: Dict, after: Dict) -> List[Dict]:
    rows = []
    for bid in sorted(before["books"]):
        b = before["books"][bid]
        a = after["books"].get(bid, {}) if after else {}
        rows.append({
            "book_id": bid, "code": b["code"],
            "pages_before": b["pages"], "pages_after": a.get("pages", ""),
            "content_before": b["content_pages"], "content_after": a.get("content_pages", ""),
            "structural_before": b["structural_pages"],
            "structural_after": a.get("structural_pages", ""),
            "children_before": b["children"], "children_after": a.get("children", ""),
            "corrupt_text_before": b["corrupt_text_units"],
            "corrupt_text_after": a.get("corrupt_text_units", ""),
            "requires_visual_no_fig_before": b["requires_visual_without_figure"],
            "requires_visual_no_fig_after": a.get("requires_visual_without_figure", ""),
            "figures_before": b["figures"], "figures_after": a.get("figures", ""),
            "structured_pages_before": b["structured_pages"],
            "structured_pages_after": a.get("structured_pages", ""),
            "resolved": "no" if not after else (
                "unchanged" if a == b else "changed"),
        })
    return rows


def write_csv(rows: List[Dict], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)
