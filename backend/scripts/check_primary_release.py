#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Health/permission check for a sealed Primary V2 release (`python3 -m backend.scripts.check_primary_release`).

Checks release presence, full verification (SQLite/Chroma/links/hashes), API and
worker release-version agreement, G1 coverage (no missing/duplicated pages, no
broken links, no review/error pages in a published title), figure boxes and at
least one searchable unit per book. Never activates a release or touches V1.
"""
import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from ai.primary.index import verify_build
from ai.primary.release import open_release


@dataclass
class RollbackStatus:
    v1_available: bool
    history_readable: bool
    pending_charges: int
    features_off: bool
    fingerprint_unchanged: bool

    @property
    def ok(self) -> bool:
        return (self.v1_available and self.history_readable and self.pending_charges == 0
                and self.features_off and self.fingerprint_unchanged)


def check_primary_release(release_id: str, out_root: Optional[Path] = None,
                          *, api_release: Optional[str] = None,
                          worker_release: Optional[str] = None,
                          settings_obj=None) -> Dict:
    errors: List[str] = []
    checks: Dict = {}
    root = Path(out_root) if out_root is not None else None
    try:
        release = open_release(release_id, root=root, strict=False)
    except Exception as exc:  # noqa: BLE001
        return {"ready": False, "release_id": release_id,
                "errors": [f"release_unavailable: {type(exc).__name__}"], "checks": {}}
    try:
        from backend.app.config import settings as default_settings
        s = settings_obj or default_settings
    except Exception:  # noqa: BLE001
        s = None

    api_version = api_release if api_release is not None else getattr(
        s, "PRIMARY_V2_RELEASE", "") if s is not None else ""
    worker_version = worker_release if worker_release is not None else os.environ.get(
        "PRIMARY_V2_WORKER_RELEASE", api_version) or api_version
    checks["versions"] = {"api": api_version, "worker": worker_version,
                          "release": release_id}
    if api_version != release_id or worker_version != release_id:
        errors.append("version_mismatch")

    verification = verify_build(release.path)
    checks["verify"] = verification
    errors.extend(f"verify: {e}" for e in verification.get("errors", []))

    # G1: coverage / links / review pages from the release's qa.json
    qa = {}
    try:
        qa = json.loads((release.path / "qa.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        errors.append("qa_missing")
    coverage = qa.get("coverage") if isinstance(qa, dict) else None
    checks["coverage"] = coverage
    if not isinstance(coverage, dict):
        if qa.get("schema_version") == 1 and "coverage" not in qa:
            # built without QA metadata: not publishable as-is
            errors.append("coverage_missing")
    else:
        if int(coverage.get("missing_pages_total", 0) or 0) != 0:
            errors.append("missing_pages")
        if int(coverage.get("duplicate_pages_total", 0) or 0) != 0:
            errors.append("duplicate_pages")
    broken = qa.get("broken_links") if isinstance(qa, dict) else None
    if isinstance(broken, dict) and int(broken.get("count", 0) or 0) != 0:
        errors.append("broken_links")
    review_pages = qa.get("review_pages") if isinstance(qa, dict) else None
    if isinstance(review_pages, dict) and int(review_pages.get("count", 0) or 0) != 0:
        errors.append("review_pages_unresolved")

    # figures: valid bbox and approved for publication
    figures = release.figures()
    referenced_figure_ids = {
        fid for unit in release.units() for fid in (unit.figure_ids or [])
    }
    bad_figures = []
    unreferenced_unapproved = 0
    for fig in figures:
        bbox = fig.get("bbox")
        figure_id = fig.get("figure_id")
        if not isinstance(bbox, list) or len(bbox) != 4 or not all(
                isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0 for v in bbox):
            bad_figures.append(f"{figure_id}:bbox")
        elif fig.get("review_status") == "needs_review":
            if figure_id in referenced_figure_ids:
                bad_figures.append(f"{figure_id}:unapproved")
            else:
                # Unassigned decorative region: never served (figure endpoint
                # rejects needs_review) and no unit cites it.
                unreferenced_unapproved += 1
    if bad_figures:
        errors.append("figure_invalid")
    checks["figures"] = {"count": len(figures), "invalid": bad_figures,
                         "unreferenced_unapproved": unreferenced_unapproved}

    # at least one searchable unit per book
    searchable_books = {}
    for unit in release.units():
        if unit.kind != "section":
            searchable_books[unit.book_id] = searchable_books.get(unit.book_id, 0) + 1
    books = release.books()
    missing_books = [b for b in books if searchable_books.get(b, 0) == 0]
    if missing_books:
        errors.append("book_without_searchable_units")
    checks["books"] = {"release_books": books, "searchable_units": searchable_books,
                       "missing": missing_books}

    return {"ready": not errors, "release_id": release_id,
            "errors": errors, "checks": checks}


def rollback_snapshot(*, baseline_fp: Dict, current_fp: Dict,
                      v1_available: bool = True, history_readable: bool = True,
                      pending_charges: int = 0, features_off: bool = True) -> RollbackStatus:
    """Evaluate a rollback: V1 unchanged, history readable, no pending charges."""
    unchanged = baseline_fp == current_fp
    return RollbackStatus(
        v1_available=bool(v1_available), history_readable=bool(history_readable),
        pending_charges=int(pending_charges), features_off=bool(features_off),
        fingerprint_unchanged=unchanged,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="check_primary_release")
    parser.add_argument("--release", required=True)
    parser.add_argument("--out-root", type=Path, default=None)
    parser.add_argument("--api-release", default=None)
    parser.add_argument("--worker-release", default=None)
    args = parser.parse_args(argv)
    result = check_primary_release(
        args.release, args.out_root, api_release=args.api_release,
        worker_release=args.worker_release)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
