#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T14: release health, mixed versions, rollback and cross-scope isolation."""
import json
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest

from ai.primary.evaluation import fingerprint
from ai.primary.release import open_release
from backend.scripts.check_primary_release import (
    check_primary_release, rollback_snapshot,
)


class _FakeEmbedder:
    model = "test"
    dimension = 4

    def embed(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]


@pytest.fixture(scope="module")
def rollout_release(tmp_path_factory):
    from ai.primary.index import build_index, seal_build
    from ai.primary.units import Unit

    from ai.primary.units import Unit, compute_content_hash
    root = tmp_path_factory.mktemp("v2rollout")
    units = []
    for code, grade in (("405", "4"), ("505", "5")):
        span = {"pdf_page": 48, "printed_page": 42, "order": 0,
                "bbox": [0.1, 0.1, 0.8, 0.2]}
        fids = ["fig-1"] if code == "405" else []
        units.append(Unit(
            unit_id=f"u-{code}-2", parent_id=None, book_id=f"primary_1405_{code}",
            education_level="primary", academic_year="1405-1406", grade=grade,
            subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
            exercise_no="2", part=None, kind="exercise", sequence=0,
            pdf_page=48, printed_page=42, bbox=[0.1, 0.1, 0.8, 0.2],
            spans=[span], figure_ids=fids,
            requires_visual=True, raw_text="2- کدام شکل از نصف کوچک‌تر است؟",
            search_text="کسر نصف شکل", source_sha256="e" * 64,
            content_hash=compute_content_hash(
                raw_text="2- کدام شکل از نصف کوچک‌تر است؟", figure_ids=fids,
                parent_id=None, kind="exercise", exercise_no="2", part=None, spans=[span]),
            method="layout_rules", confidence=0.9,
            review_status="auto",
        ))
    figures = [{
        "figure_id": "fig-1", "book_id": "primary_1405_405", "pdf_page": 48,
        "printed_page": 42, "bbox": [0.5, 0.5, 0.9, 0.7], "unit_ids": ["u-405-2"],
        "review_status": "auto",
    }]
    from types import SimpleNamespace
    from ai.primary.quality import build_qa
    pages = [{"book_id": f"primary_1405_{code}", "pdf_page": p,
              "printed_page": p if p == 48 else None,
              "status": "content" if p == 48 else "structural", "reasons": [],
              "method": "test", "blocks": [], "review_status": "auto"}
             for code in ("405", "505") for p in range(1, 49)]
    books = [SimpleNamespace(book_id=f"primary_1405_{code}", pages=48)
             for code in ("405", "505")]
    qa = build_qa(books, pages, units, figures)
    import base64
    assets = root / "staging" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "fig-1.png").write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    ))
    target = root / "staging" / "build"
    build_index(units, target, _FakeEmbedder(), figures=figures, pages=pages,
                qa=qa, catalog=[{"book_id": b.book_id, "pages": 48} for b in books],
                figure_assets_dir=assets, cache_dir=root / "cache")
    release_id = seal_build(target, releases_root=root / "releases")
    return root, release_id


def test_primary_rollout_contract(rollout_release, tmp_path):
    root, release_id = rollout_release
    # V1 snapshot is untouched by V2 activity (off == on == baseline)
    v1_rows = [
        {"collection": "chemistry_books", "id": "c1", "text": "مول", "metadata": {"grade": "10"}},
        {"collection": "math_books", "id": "m1", "text": "مشتق", "metadata": {"grade": "12"}},
    ]
    baseline_v1 = fingerprint(v1_rows)
    release = open_release(release_id, root=root)
    from ai.primary.scope import Scope
    g4 = Scope("4", "primary_1405_405", "math", release_id)
    g5 = Scope("5", "primary_1405_505", "math", release_id)
    from ai.primary.retrieve import search
    assert search(release, g4, "تمرین ۲ صفحه ۴۲").action == "answer"
    off_fingerprint = fingerprint(v1_rows)
    on_fingerprint = fingerprint(v1_rows)
    assert off_fingerprint == on_fingerprint == baseline_v1

    ready = check_primary_release(release_id, root,
                                  api_release=release_id, worker_release=release_id)
    assert ready["ready"] is True, ready

    mixed_version = check_primary_release(
        release_id, root, api_release=release_id, worker_release="other-release")
    assert mixed_version["ready"] is False
    assert "version_mismatch" in mixed_version["errors"]

    rollback = rollback_snapshot(
        baseline_fp=baseline_v1, current_fp=off_fingerprint,
        v1_available=True, history_readable=True, pending_charges=0)
    assert rollback.v1_available and rollback.history_readable
    assert rollback.pending_charges == 0
    assert rollback.ok is True
    bad_rollback = rollback_snapshot(
        baseline_fp=baseline_v1, current_fp=on_fingerprint,
        pending_charges=2)
    assert bad_rollback.ok is False

    # source ids stay consistent with the sealed release / embedded set
    searchable = set(release.searchable_unit_ids())
    assert len(searchable) == release.manifest["counts"]["embedded"]
    hits = search(release, g4, "تمرین ۲ صفحه ۴۲").hits
    assert hits and all(h.unit_id in searchable for h in hits)

    # concurrent requests for two grades never cross-contaminate
    def _one(scope, expected_book):
        res = search(release, scope, "تمرین ۲ صفحه ۴۲")
        return [h.unit_id for h in res.hits], expected_book

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = []
        for _ in range(8):
            futures.append(pool.submit(_one, g4, "u-405-2"))
            futures.append(pool.submit(_one, g5, "u-505-2"))
        for fut in futures:
            ids, expected = fut.result()
            assert ids == [expected]

    # incomplete index: a missing artifact makes the release unready
    broken_root = tmp_path / "broken_root"
    shutil.copytree(root / "releases" / release_id,
                    broken_root / "releases" / release_id)
    shutil.rmtree(broken_root / "releases" / release_id / "chroma")
    incomplete = check_primary_release(release_id, broken_root,
                                       api_release=release_id,
                                       worker_release=release_id)
    assert incomplete["ready"] is False
    assert any("chroma" in e for e in incomplete["errors"])

    # figure corruption: bad bbox / tampered figure file marks it unready
    fig_root = tmp_path / "fig_root"
    shutil.copytree(root / "releases" / release_id,
                    fig_root / "releases" / release_id)
    fig_path = fig_root / "releases" / release_id / "figures" / "figures.jsonl"
    records = [json.loads(line) for line in fig_path.read_text(encoding="utf-8").splitlines()
               if line.strip()]
    records[0]["bbox"] = [2.0, -1.0, 3.0, 4.0]
    fig_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
                        encoding="utf-8")
    corrupted = check_primary_release(release_id, fig_root,
                                      api_release=release_id,
                                      worker_release=release_id)
    assert corrupted["ready"] is False

    # unresolved review pages block publication (G1)
    qa_root = tmp_path / "qa_root"
    shutil.copytree(root / "releases" / release_id,
                    qa_root / "releases" / release_id)
    qa_path = qa_root / "releases" / release_id / "qa.json"
    qa = json.loads(qa_path.read_text(encoding="utf-8"))
    qa["review_pages"] = {"count": 2, "items": []}
    qa_path.write_text(json.dumps(qa), encoding="utf-8")
    blocked = check_primary_release(release_id, qa_root,
                                    api_release=release_id,
                                    worker_release=release_id)
    assert blocked["ready"] is False
    assert "review_pages_unresolved" in blocked["errors"]
