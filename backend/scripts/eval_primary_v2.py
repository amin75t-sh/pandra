#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline evaluation CLI for Primary V2 (`python3 -m backend.scripts.eval_primary_v2`).

T01 provides `baseline`. Later tasks add `compare` and `report`. The tool never
opens the live V1 store: it reads a copied snapshot file and writes reports
under `ai/output/primary_v2/reports/<run_id>/` (or an explicit `--out-root`).
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from ai.config.paths import OUTPUT_DIR
from ai.primary.evaluation import (
    fingerprint, load_records, load_v1_scenarios, safe_settings, validate_run_id,
)

LIVE_V1_ROOT = Path(OUTPUT_DIR).resolve()
V2_ROOT = LIVE_V1_ROOT / "primary_v2"


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _guard_snapshot(snapshot: Path) -> Path:
    """Refuse the live V1 store or any directory as a snapshot input."""
    resolved = Path(snapshot).expanduser().resolve()
    if resolved.is_dir():
        if _is_under(resolved, LIVE_V1_ROOT) or resolved == LIVE_V1_ROOT:
            raise PermissionError("refusing to open the live V1 store; pass a copied snapshot file")
        raise PermissionError("snapshot must be a file, not a directory")
    if _is_under(resolved, LIVE_V1_ROOT) and not _is_under(resolved, V2_ROOT):
        raise PermissionError("refusing a snapshot path inside the live V1 output root")
    if not resolved.exists():
        raise FileNotFoundError(f"snapshot not found: {resolved}")
    return resolved


def _guard_out_root(out_root: Optional[Path]) -> Path:
    root = Path(out_root).expanduser().resolve() if out_root else V2_ROOT
    if _is_under(root, LIVE_V1_ROOT) and not _is_under(root, V2_ROOT) and root != V2_ROOT:
        raise PermissionError("V2 reports may only be written under ai/output/primary_v2/")
    return root


def _git_state() -> Dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                                text=True, timeout=5).stdout.strip()
        status = subprocess.run(["git", "status", "--porcelain"], capture_output=True,
                                text=True, timeout=5).stdout.splitlines()
        return {"commit": commit or None, "dirty_files": len(status)}
    except Exception:  # noqa: BLE001
        return {"commit": None, "dirty_files": None}


def _write_json(path: Path, payload: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
                   encoding="utf-8")
    os.replace(tmp, path)


def run(snapshot: Path, run_id: str, out_root: Optional[Path] = None,
        scenarios_path: Optional[Path] = None) -> Dict:
    """Record the V1 baseline fingerprint, safe settings and 90 guard scenarios."""
    validate_run_id(run_id)
    snapshot_path = _guard_snapshot(snapshot)
    out = _guard_out_root(out_root)
    records = load_records(snapshot_path)
    report = {
        "schema_version": 1,
        "kind": "v1_baseline",
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git": _git_state(),
        "source": {"snapshot_name": snapshot_path.name, "records": len(records)},
        "fingerprint": fingerprint(records),
        "settings": safe_settings(),
        "scenarios": load_v1_scenarios(scenarios_path),
    }
    _write_json(out / "reports" / run_id / "baseline.json", report)
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="eval_primary_v2")
    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("baseline", help="record the V1 baseline snapshot")
    p_base.add_argument("--snapshot", required=True, type=Path)
    p_base.add_argument("--run-id", required=True)
    p_base.add_argument("--out-root", type=Path, default=None)
    p_base.add_argument("--scenarios", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.command == "baseline":
        report = run(args.snapshot, args.run_id, args.out_root, args.scenarios)
        print(json.dumps({"run_id": args.run_id, "fingerprint": report["fingerprint"]},
                         ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
