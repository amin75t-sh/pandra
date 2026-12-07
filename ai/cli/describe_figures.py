#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Describe textbook figure crops with the vision model, once each.

The tutor attaches a page crop to answers that cite a chunk in
`ai/output/figures/manifest.json`. The crop alone tells a student nothing, so
each unique crop gets a short Persian description here, offline; the answer
path only reads `descriptions.json` and never calls a model (§ spec
2026-12-06-tutor-figure-cards).

Resumable by design: entries already in `descriptions.json` are skipped unless
`--force`, and the file is rewritten atomically after every completion, so an
interrupted run keeps what it finished. A crop with an empty description is a
legitimate result ("nothing legible"); it stays in the file and the answer path
falls back to the deterministic page caption.

Usage:
  python3 -m ai.cli.describe_figures
  python3 -m ai.cli.describe_figures --workers 6 --limit 20
  python3 -m ai.cli.describe_figures --books geometry_10,biology_10
  python3 -m ai.cli.describe_figures --force          # re-describe everything
"""
import argparse
import base64
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

from ai.config import OUTPUT_DIR
from ai.config.prompts import render_prompt
from ai.common.logging import get_logger
from ai.rag import vision

log = get_logger("ai.cli.describe_figures")

FIGURES_DIR = os.path.join(OUTPUT_DIR, "figures")
MANIFEST_PATH = os.path.join(FIGURES_DIR, "manifest.json")
DESCRIPTIONS_PATH = os.path.join(FIGURES_DIR, "descriptions.json")
VISION_MODEL = vision.VISION_MODEL

_DescribeFn = Callable[..., Dict[str, object]]


def iter_manifest_paths(manifest: dict) -> List[str]:
    """Unique figure paths in first-seen order (several chunks share a page).

    Accepts a mapping or a list of entries and skips anything without a string
    `path`, so a manifest written in another shape cannot crash the batch.
    """
    if isinstance(manifest, dict):
        entries = manifest.values()
    elif isinstance(manifest, (list, tuple)):
        entries = manifest
    else:
        return []
    seen, out = set(), []
    for entry in entries:
        path = entry.get("path") if isinstance(entry, dict) else None
        if isinstance(path, str) and path and path not in seen:
            seen.add(path)
            out.append(path)
    return out


def pending_paths(paths: List[str], existing: dict, force: bool) -> List[str]:
    if force:
        return list(paths)
    return [p for p in paths if p not in existing]


def _describe_one(path: str, figures_dir: str, prompt: str,
                  describe: _DescribeFn) -> Dict[str, object]:
    full = os.path.join(figures_dir, path)
    with open(full, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    out = describe(b64, mime="image/png", prompt=prompt)
    return {
        "description": str(out.get("description") or "").strip(),
        "labels": list(out.get("labels") or []),
        "model": VISION_MODEL,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def describe_paths(paths: List[str], figures_dir: str, existing: dict, *,
                   describe: _DescribeFn = vision.describe_figure,
                   workers: int = 4,
                   save_path: Optional[str] = None) -> Dict[str, dict]:
    """Describe `paths` and return only the newly described entries.

    A missing file or a provider failure for one crop is logged and skipped;
    the rest continue. When `save_path` is set, the merged map is written
    atomically after every completion so an interrupted run resumes.
    """
    prompt = render_prompt("figure_describer.system")
    described: Dict[str, dict] = {}
    lock = threading.Lock()
    runnable = [p for p in paths if os.path.exists(os.path.join(figures_dir, p))]
    for p in paths:
        if p not in runnable:
            log.warning("figure missing on disk, skipping: %s", p)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(_describe_one, p, figures_dir, prompt, describe): p
                   for p in runnable}
        for fut in as_completed(futures):
            path = futures[fut]
            try:
                record = fut.result()
            except Exception as e:  # noqa: BLE001 - one bad crop must not stop the batch
                log.warning("describe failed for %s: %s: %s", path, type(e).__name__, e)
                continue
            with lock:
                described[path] = record
                if save_path:
                    save_descriptions(save_path, {**existing, **described})
            log.info("described %s: %s", path, record["description"][:80])
    return described


def save_descriptions(path: str, descriptions: dict) -> None:
    """Atomically replace the JSON file (readers never see a partial write)."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(descriptions, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _load_existing(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true",
                    help="re-describe entries that already exist")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--books", default="",
                    help="comma-separated book ids (default: all in the manifest)")
    ap.add_argument("--limit", type=int, default=0,
                    help="describe at most N crops this run")
    args = ap.parse_args(argv)

    with open(MANIFEST_PATH, encoding="utf-8") as f:
        manifest = json.load(f)
    paths = iter_manifest_paths(manifest)
    if args.books:
        wanted = {b.strip() for b in args.books.split(",") if b.strip()}
        paths = [p for p in paths if p.split("/", 1)[0] in wanted]
    existing = _load_existing(DESCRIPTIONS_PATH)
    pending = pending_paths(paths, existing, args.force)
    if args.limit > 0:
        pending = pending[:args.limit]
    if not pending:
        print("nothing to describe")
        return 0

    print(f"describing {len(pending)} of {len(paths)} unique crops "
          f"with {VISION_MODEL} ({args.workers} workers)")
    described = describe_paths(pending, FIGURES_DIR, existing,
                               workers=args.workers, save_path=DESCRIPTIONS_PATH)
    failed = len(pending) - len(described)
    print(f"described {len(described)}, failed {failed} "
          f"(total {len(existing) + len(described)} entries in {DESCRIPTIONS_PATH})")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
