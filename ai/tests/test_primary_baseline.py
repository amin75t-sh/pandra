#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T01: freeze the high-school (V1) semantic baseline contract.

The baseline fingerprint must depend on content (collection, id, text AND
metadata) and never on iteration order. Running the baseline tool must refuse
the live V1 store and only write to an isolated report directory.
"""
import json
from pathlib import Path

import pytest

from ai.primary.evaluation import fingerprint


FIXTURE = Path(__file__).parent / "fixtures" / "primary" / "v1_scenarios.json"


def _rows():
    return [
        {"collection": "chemistry_books", "id": "c1",
         "text": "مول مقداری از ماده است.", "metadata": {"book_id": "shimi_10", "grade": "10"}},
        {"collection": "chemistry_books", "id": "c2",
         "text": "پیوند کووالانسی", "metadata": {"book_id": "shimi_10", "grade": "10"}},
        {"collection": "math_books", "id": "m1",
         "text": "مشتق تابع", "metadata": {"book_id": "riazi_12", "grade": "12"}},
    ]


def test_primary_baseline_contract(tmp_path):
    rows = _rows()
    first = fingerprint(rows)
    assert first == fingerprint(list(reversed(rows)))
    assert first["count"] == 3
    assert first["collections"] == {"chemistry_books": 2, "math_books": 1}
    assert isinstance(first["sha256"], str) and len(first["sha256"]) == 64

    # same document count, changed text -> different fingerprint
    changed_text = [dict(r) for r in rows]
    changed_text[1]["text"] = "پیوند یونی"
    assert fingerprint(changed_text) != first

    # same count, changed metadata -> different fingerprint
    changed_meta = [dict(r) for r in rows]
    changed_meta[0]["metadata"] = {"book_id": "shimi_11", "grade": "11"}
    assert fingerprint(changed_meta) != first

    # duplicate ids are surfaced, not silently collapsed
    dup = rows + [dict(rows[0])]
    assert fingerprint(dup)["duplicate_ids"] == 1


def test_baseline_run_writes_only_isolated_report(tmp_path):
    from backend.scripts import eval_primary_v2 as baseline

    snapshot = tmp_path / "snapshot.jsonl"
    snapshot.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in _rows()),
                        encoding="utf-8")
    out_root = tmp_path / "v2out"
    result = baseline.run(snapshot=snapshot, run_id="run-1", out_root=out_root)
    report = out_root / "reports" / "run-1" / "baseline.json"
    assert report.exists()
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["fingerprint"]["count"] == 3
    assert saved["fingerprint"]["sha256"] == result["fingerprint"]["sha256"]
    assert "settings" in saved and "scenarios" in saved
    # no secret-looking value can leak into the report
    blob = report.read_text(encoding="utf-8").lower()
    assert "api_key" not in blob and "secret" not in blob and "password" not in blob


def test_baseline_refuses_live_v1_root(tmp_path):
    from backend.scripts import eval_primary_v2 as baseline
    from ai.config.paths import OUTPUT_DIR

    live_v1_root = Path(OUTPUT_DIR)
    with pytest.raises(PermissionError):
        baseline.run(snapshot=live_v1_root, run_id="run-x", out_root=tmp_path / "o")

    # a file directly inside the live V1 output is also rejected
    live_file = live_v1_root / "chunks_clean.jsonl"
    with pytest.raises(PermissionError):
        baseline.run(snapshot=live_file, run_id="run-x", out_root=tmp_path / "o")


def test_baseline_rejects_unsafe_run_id(tmp_path):
    from backend.scripts import eval_primary_v2 as baseline

    snapshot = tmp_path / "s.jsonl"
    snapshot.write_text("", encoding="utf-8")
    for bad in ("../escape", "a/b", "", "x\ny"):
        with pytest.raises(ValueError):
            baseline.run(snapshot=snapshot, run_id=bad, out_root=tmp_path / "o")


def test_v1_guard_fixture_has_90_balanced_scenarios():
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert len(cases) == 90
    assert len({c["case_id"] for c in cases}) == 90
    for grade in ("10", "11", "12"):
        grade_cases = [c for c in cases if c["grade"] == grade]
        assert len(grade_cases) == 30
        for major in ("riazi", "tajrobi", "ensani"):
            assert sum(1 for c in grade_cases if c["major"] == major) == 10
    required = {"case_id", "split", "grade", "subject_id", "book_code", "prompt",
                "channel", "expected_action", "accepted_spans", "required_figures",
                "forbidden_scopes", "rubric"}
    for c in cases:
        assert required <= set(c)
        assert c["book_code"] not in c["forbidden_scopes"]
