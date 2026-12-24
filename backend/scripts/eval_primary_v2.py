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



# ---- T08: pilot comparison and report --------------------------------------

def load_cases(path: Optional[Path] = None):
    from ai.primary.evaluation import split_cases
    default = Path(__file__).resolve().parents[2] / "ai" / "tests" / "fixtures" / "primary" / "cases.json"
    data = json.loads(Path(path or default).read_text(encoding="utf-8"))
    return data


def _offline_query_embedder(text: str):
    raise RuntimeError("offline compare: dense embedder disabled (use an explicit test provider)")


def _valid_baseline(baseline) -> bool:
    if not isinstance(baseline, dict) or baseline.get("missing"):
        return False
    sha = str(baseline.get("sha256") or "")
    count = baseline.get("count")
    return len(sha) == 64 and all(c in "0123456789abcdef" for c in sha.lower()) and isinstance(count, int) and count > 0


def compare(release_id: str, run_id: str, out_root: Optional[Path] = None,
            *, cases_path: Optional[Path] = None, query_embedder=None,
            allow_remote: bool = False, max_requests: int = 0) -> Dict:
    """Evaluate a sealed release against tuning + blind acceptance cases."""
    from ai.primary.evaluation import gate, score, split_cases
    from ai.primary.query import parse_query  # noqa: F401 -- parsing exercised via search
    from ai.primary.release import open_release
    from ai.primary.retrieve import search
    from ai.primary.scope import Scope

    validate_run_id(run_id)
    out = _guard_out_root(out_root)
    release = open_release(release_id, root=out)
    cases = load_cases(cases_path)
    if allow_remote and int(max_requests or 0) <= 0:
        raise ValueError("--allow-remote requires --max-requests N (N > 0)")
    if query_embedder is None:
        if allow_remote:
            from ai.primary.retrieve import embed_query as _remote_embed
            query_embedder = _remote_embed
        else:
            query_embedder = _offline_query_embedder
    embedder_calls = {"n": 0}
    remote_budget = {"n": 0}
    _inner_embedder = query_embedder

    def _counted_embedder(text):
        embedder_calls["n"] += 1
        if allow_remote:
            remote_budget["n"] += 1
            if remote_budget["n"] > int(max_requests or 0):
                raise RuntimeError("embedding request budget exhausted")
        return _inner_embedder(text)
    query_embedder = _counted_embedder
    results_by_id = {}
    retrieval_errors = 0
    for case in cases:
        cid = str(case["case_id"])
        scope = Scope(
            grade=str(case["grade"]),
            book_id=f"primary_1405_{case['book_code']}",
            subject_id=str(case["subject_id"]),
            release_id=release.release_id,
        )
        try:
            result = search(release, scope, case["prompt"],
                            query_embedder=query_embedder)
            row = result.to_dict()
            row["case_id"] = cid
            if row.get("reason") and "dense_unavailable" in str(row.get("reason")):
                row["dense_unavailable"] = True
        except Exception as exc:  # noqa: BLE001 -- record as a failed case
            retrieval_errors += 1
            row = {"case_id": cid, "action": "error", "hits": [], "context": [],
                   "reason": f"error: {type(exc).__name__}: {exc}"}
        results_by_id[cid] = row

    baseline_path = out / "reports" / run_id / "baseline.json"
    baseline = {"missing": True}
    if baseline_path.exists():
        try:
            candidate = json.loads(baseline_path.read_text(encoding="utf-8")).get("fingerprint")
            if _valid_baseline(candidate):
                baseline = candidate
            else:
                baseline = {"missing": True, "reason": "invalid_baseline_fingerprint"}
        except Exception:  # noqa: BLE001
            baseline = {"missing": True, "reason": "unreadable_baseline"}

    split_metrics = {}
    split_gates = {}
    all_failures = []
    dense_unavailable = 0
    for split in ("tuning", "acceptance"):
        split_cases_list = split_cases(cases, split)
        split_results = [results_by_id[c["case_id"]] for c in split_cases_list
                         if c["case_id"] in results_by_id]
        dense_unavailable_for_split = sum(1 for r in split_results if r.get("dense_unavailable"))
        dense_unavailable += dense_unavailable_for_split
        error_for_split = sum(1 for r in split_results if r.get("action") == "error")
        metrics = score(split_cases_list, split_results, baseline=None
                        if baseline.get("missing") else dict(baseline))
        split_metrics[split] = metrics.to_dict()
        split_gates[split] = bool(
            dense_unavailable_for_split == 0
            and error_for_split == 0
            and not metrics.baseline_missing
            and gate(metrics, baseline=None
                     if baseline.get("missing") else dict(baseline)))
        for fail in metrics.failures:
            all_failures.append({"split": split, **fail})

    metrics_payload = {
        "schema_version": 1,
        "release_id": release_id,
        "run_id": run_id,
        "baseline": baseline,
        "splits": split_metrics,
        "gates": split_gates,
        "expansion_allowed": bool(split_gates.get("acceptance")
                                  and split_gates.get("tuning")),
        "hybrid_complete": bool(dense_unavailable == 0 and retrieval_errors == 0),
        "retrieval_errors": retrieval_errors,
    }
    costs = {
        "schema_version": 1, "run_id": run_id, "release_id": release_id,
        # Actual measured counts (never a hard-coded zero): embedder_calls
        # counts every invocation of the supplied/default query embedder;
        # provider_calls counts only calls that could reach an external
        # provider (remote mode). Offline mode never invokes a remote embedder.
        "provider_calls": remote_budget["n"] if allow_remote else 0,
        "embedder_calls": embedder_calls["n"],
        "remote_allowed": bool(allow_remote),
        "max_requests": int(max_requests or 0),
        "retrieval_calls": len(results_by_id),
        "dense_unavailable_cases": dense_unavailable,
        "estimated_cost": None,
        "note": "offline retrieval comparison; no paid OCR/LLM/embedding call billed",
    }
    coverage = {}
    qa_path = release.path / "qa.json"
    if qa_path.exists():
        try:
            coverage = json.loads(qa_path.read_text(encoding="utf-8")).get("coverage", {})
        except Exception:  # noqa: BLE001
            coverage = {}
    report_dir = out / "reports" / run_id
    _write_json(report_dir / "metrics.json", metrics_payload)
    _write_json(report_dir / "failures.json",
                {"schema_version": 1, "run_id": run_id, "items": all_failures})
    _write_json(report_dir / "costs.json", costs)
    if baseline.get("missing"):
        _write_json(report_dir / "baseline.json",
                    {"schema_version": 1, "run_id": run_id, "missing": True,
                     "note": "no V1 baseline supplied for this run"})
    if coverage:
        _write_json(report_dir / "coverage.json",
                    {"schema_version": 1, "run_id": run_id, **coverage})
    return metrics_payload


def report(run_id: str, out_root: Optional[Path] = None) -> Dict:
    """Summarize the report artifacts for a run and write rollback notes."""
    validate_run_id(run_id)
    out = _guard_out_root(out_root)
    report_dir = out / "reports" / run_id
    if not report_dir.is_dir():
        raise FileNotFoundError(f"no reports for run {run_id}")
    summary: Dict = {"run_id": run_id, "files": sorted(p.name for p in report_dir.iterdir())}
    metrics_path = report_dir / "metrics.json"
    if metrics_path.exists():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        summary["release_id"] = metrics.get("release_id")
        summary["gates"] = metrics.get("gates")
        summary["expansion_allowed"] = metrics.get("expansion_allowed")
        for split in ("tuning", "acceptance"):
            m = (metrics.get("splits") or {}).get(split) or {}
            summary[split] = {k: m.get(k) for k in (
                "answerable_cases", "negative_cases", "top5_before_parent",
                "exact_first", "visual_accuracy", "cross_scope_hits",
                "cross_level_hits", "required_figure_missing", "empty_answers")}
    lines = [f"# Primary V2 report — run {run_id}", ""]
    if "release_id" in summary:
        lines.append(f"- release: `{summary['release_id']}`")
        lines.append(f"- expansion_allowed: `{summary.get('expansion_allowed')}`")
    for split in ("tuning", "acceptance"):
        if split in summary:
            lines.append(f"- {split}: {json.dumps(summary[split], ensure_ascii=False)}")
    write_root = out
    rollback = (
        "# Rollback — Primary V2\n\n"
        "1. Set PRIMARY_V2_ENABLED=false (and PRIMARY_V2_LEARNING_ENABLED=false) in both API and worker, then restart both.\n"
        "2. Keep the previous release directory under ai/output/primary_v2/releases/ for history; do not delete data.\n"
        "3. V1 collections and ai/output/chroma_db are never modified by V2; V1 requests continue unchanged.\n"
        "4. Pending V2 generation jobs must be cancelled or refunded through the existing billing release path.\n"
        "5. Verify: V1 baseline fingerprint unchanged; primary history still readable; no new V2 charges.\n"
    )
    if not (report_dir / "rollback.md").exists():
        (report_dir / "rollback.md").write_text(rollback, encoding="utf-8")
    (report_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary["report_dir"] = str(report_dir)
    return summary

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="eval_primary_v2")
    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("baseline", help="record the V1 baseline snapshot")
    p_base.add_argument("--snapshot", required=True, type=Path)
    p_base.add_argument("--run-id", required=True)
    p_base.add_argument("--out-root", type=Path, default=None)
    p_base.add_argument("--scenarios", type=Path, default=None)

    p_cmp = sub.add_parser("compare", help="evaluate a sealed release against cases")
    p_cmp.add_argument("--release", required=True)
    p_cmp.add_argument("--run-id", required=True)
    p_cmp.add_argument("--out-root", type=Path, default=None)
    p_cmp.add_argument("--cases", type=Path, default=None)
    p_cmp.add_argument("--allow-remote", action="store_true")
    p_cmp.add_argument("--max-requests", type=int, default=0)

    p_rep = sub.add_parser("report", help="summarize run reports")
    p_rep.add_argument("--run-id", required=True)
    p_rep.add_argument("--out-root", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.command == "baseline":
        result = run(args.snapshot, args.run_id, args.out_root, args.scenarios)
        print(json.dumps({"run_id": args.run_id, "fingerprint": result["fingerprint"]},
                         ensure_ascii=False))
        return 0
    if args.command == "compare":
        if args.allow_remote and int(args.max_requests or 0) <= 0:
            raise SystemExit("--allow-remote requires --max-requests N (N > 0)")
        payload = compare(args.release, args.run_id, args.out_root,
                          cases_path=args.cases, allow_remote=args.allow_remote,
                          max_requests=args.max_requests)
        print(json.dumps({
            "run_id": args.run_id, "release_id": args.release,
            "gates": payload["gates"],
            "expansion_allowed": payload["expansion_allowed"],
            "acceptance": {k: payload["splits"]["acceptance"].get(k) for k in (
                "answerable_cases", "top5_before_parent", "exact_first",
                "visual_accuracy", "cross_scope_hits")},
        }, ensure_ascii=False))
        return 0 if payload["expansion_allowed"] else 1
    if args.command == "report":
        summary = report(args.run_id, args.out_root)
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
