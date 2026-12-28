#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T06: isolated, versioned primary index/release contract."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ai.primary.units import Unit, compute_content_hash


class FakeEmbedder:
    def __init__(self, dimension=4, model="fake-embed"):
        self.dimension = dimension
        self.model = model
        self.calls = 0
        self.texts_seen = []

    def embed(self, texts):
        self.calls += 1
        out = []
        for text in texts:
            self.texts_seen.append(text)
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vec = [((digest[i] % 97) / 97.0) for i in range(self.dimension)]
            out.append(vec)
        return out


def _unit(book_id="primary_1405_405", grade="4", subject_id="math", uid="c1",
          parent="p1", kind="exercise", raw="2- کدام شکل از نصف کوچک‌تر است؟",
          page=48, printed=42, order=1, seq=1, bbox=None, exercise_no="2",
          figure_ids=None):
    bbox = bbox or [0.1, 0.2, 0.8, 0.3]
    span = {"pdf_page": page, "printed_page": printed, "order": order, "bbox": bbox}
    parent_id = None if kind == "section" else parent
    fig_list = list(figure_ids or [])
    chash = compute_content_hash(
        raw_text=raw, figure_ids=fig_list, parent_id=parent_id,
        kind=kind, exercise_no=exercise_no, part=None, spans=[span],
    )
    return Unit(
        unit_id=uid, parent_id=parent_id, book_id=book_id, education_level="primary",
        academic_year="1405-1406", grade=grade, subject_id=subject_id,
        chapter_id="1", lesson_id=None, section="تمرین", exercise_no=exercise_no,
        part=None, kind=kind, sequence=seq, pdf_page=page, printed_page=printed,
        bbox=bbox, spans=[span], figure_ids=fig_list,
        requires_visual=True, raw_text=raw,
        search_text=f"ریاضی تمرین {raw}", source_sha256="c" * 64,
        content_hash=chash,
        method="layout_rules", confidence=0.9, review_status="auto",
    )


def _math_units(figure_ids=None):
    parent = _unit(uid="parent-math", kind="section", raw="تمرین\n2- کدام شکل از نصف کوچک‌تر است؟",
                   exercise_no=None, seq=0, order=0, bbox=[0.1, 0.1, 0.9, 0.35])
    parent.spans = [
        {"pdf_page": 48, "printed_page": 42, "order": 0, "bbox": [0.1, 0.1, 0.9, 0.18]},
        {"pdf_page": 48, "printed_page": 42, "order": 1, "bbox": [0.1, 0.2, 0.8, 0.3]},
    ]
    parent.bbox = [0.1, 0.1, 0.9, 0.3]
    parent.content_hash = compute_content_hash(
        raw_text=parent.raw_text, figure_ids=parent.figure_ids, parent_id=parent.parent_id,
        kind=parent.kind, exercise_no=parent.exercise_no, part=parent.part, spans=parent.spans,
    )
    child1 = _unit(uid="math-c1", parent="parent-math", seq=1, order=1, figure_ids=figure_ids)
    child2 = _unit(uid="math-c2", parent="parent-math", seq=2, order=2,
                   raw="3- شکل زیر را رنگ کنید.", exercise_no="3")
    return [parent, child1, child2]


def _valid_pages_and_qa(units, figures):
    from types import SimpleNamespace
    from ai.primary.quality import build_qa
    by_book = {}
    covered = {}
    for u in units:
        by_book.setdefault(u.book_id, 0)
        covered.setdefault(u.book_id, set())
    pages = []
    for u in units:
        by_book[u.book_id] = max(by_book[u.book_id], int(u.pdf_page))
        for sp in (u.spans or []):
            pg = int(sp.get("pdf_page") or 0)
            by_book[u.book_id] = max(by_book[u.book_id], pg)
            if u.kind != "section":
                covered[u.book_id].add(pg)
    for bid, n in sorted(by_book.items()):
        for p in range(1, n + 1):
            st = "content" if p in covered.get(bid, set()) else "structural"
            pages.append({"book_id": bid, "pdf_page": p, "printed_page": p if st == "content" else None,
                          "status": st, "reasons": [], "method": "test",
                          "blocks": [], "review_status": "auto"})
    books = [SimpleNamespace(book_id=bid, pages=n) for bid, n in sorted(by_book.items())]
    qa = build_qa(books, pages, units, figures or [])
    return pages, books, qa


def _build(tmp_path, units, embedder=None, *, figures=None, name="b1", cache_dir=None,
           figure_assets_dir=None):
    from ai.primary.index import build_index

    embedder = embedder or FakeEmbedder()
    target = tmp_path / "staging" / name
    pages, books, qa = _valid_pages_and_qa(units, figures or [])
    report = build_index(units, target, embedder, figures=figures or [],
                         pages=pages, catalog=[{"book_id": b.book_id, "pages": b.pages} for b in books],
                         qa=qa, cache_dir=cache_dir or (tmp_path / "cache"),
                         figure_assets_dir=figure_assets_dir)
    return report, target, embedder


def test_primary_index_contract(tmp_path, monkeypatch):
    from ai.primary.index import build_index, verify_build, seal_build
    from ai.primary.release import open_release

    # V1 store must never be touched
    import ai.index.vector_store as v1_store
    def _forbidden(*a, **kw):
        raise AssertionError("V1 store must not be called")
    monkeypatch.setattr(v1_store, "get_store", _forbidden)

    v1_dir = tmp_path / "v1_chroma"
    v1_dir.mkdir()
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(v1_dir))

    import base64
    units = _math_units(figure_ids=["fig-1"])
    figures = [{
        "figure_id": "fig-1", "book_id": "primary_1405_405", "pdf_page": 48,
        "printed_page": 42, "bbox": [0.5, 0.4, 0.9, 0.6], "unit_ids": ["math-c1"],
    }]
    assets = tmp_path / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "fig-1.png").write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    ))
    report, target, embedder = _build(tmp_path, units, figures=figures, figure_assets_dir=assets)
    from ai.primary.index import collection_name
    assert collection_name("math") == "primary_math_books"
    assert report.collection("math") == "primary_math_books"
    assert report.build_id
    assert report.embedded == 2 and report.units == 3
    assert embedder.calls == 1
    # only children are embedded; parents are not
    assert all("parent" not in t for t in embedder.texts_seen)

    verified = verify_build(target)
    assert verified["ok"] is True

    release_root = tmp_path
    release_id = seal_build(target, releases_root=tmp_path / "releases")
    assert release_id == report.build_id

    reopened = open_release(release_id, root=release_root)
    original = {u.unit_id: u for u in units}
    uid = "math-c1"
    assert reopened.unit(uid).spans == original[uid].spans
    assert reopened.unit(uid).parent_id == original[uid].parent_id
    assert reopened.unit(uid).figure_ids == ["fig-1"]
    assert reopened.unit("parent-math").kind == "section"
    assert reopened.collection("math") == "primary_math_books"
    assert reopened.searchable_unit_ids() == ["math-c1", "math-c2"]
    assert reopened.figure("fig-1")["unit_ids"] == ["math-c1"]
    # release reports, not activation
    assert (target / "release.json").exists() is False  # moved by seal
    manifest = json.loads((release_root / "releases" / release_id / "release.json")
                          .read_text(encoding="utf-8"))
    assert manifest["counts"]["children"] == 2
    assert manifest["embedding"]["model"] == "fake-embed"
    assert manifest["embedding"]["dimension"] == 4
    assert manifest["sealed"] is False
    assert v1_dir.exists() and not list(v1_dir.iterdir())

    # open in a fresh process
    code = (
        "import json,sys; from ai.primary.release import open_release;"
        f"r=open_release({release_id!r}, root={str(release_root)!r});"
        "u=r.unit('math-c1'); print(json.dumps({'spans':u.spans,'parent':u.parent_id,'c':r.collection('math')}))"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(Path(__file__).resolve().parents[2]),
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["c"] == "primary_math_books"
    assert data["spans"] == original[uid].spans
    assert data["parent"] == original[uid].parent_id


def test_mid_batch_failure_is_resumable_and_leaves_no_release(tmp_path):
    from ai.primary.index import build_index, verify_build

    units = _math_units()
    # force more than one batch (batch size 1 via keyword)
    class Failing(FakeEmbedder):
        def embed(self, texts):
            if self.calls == 1:
                self.calls += 1
                raise RuntimeError("network down mid-batch")
            return super().embed(texts)

    failing = Failing()
    target = tmp_path / "staging" / "broken"
    with pytest.raises(RuntimeError):
        build_index(units, target, failing, batch_size=1, cache_dir=tmp_path / "cache")
    assert not target.exists() or not verify_build(target)["ok"]

    fixed = FakeEmbedder()
    report = build_index(units, target, fixed, batch_size=1, cache_dir=tmp_path / "cache")
    # first successful child embedding was cached before the failure
    assert fixed.calls < 2
    assert report.embedded == 2


def test_wrong_vector_dimension_rejected(tmp_path):
    from ai.primary.index import build_index

    class BadDim(FakeEmbedder):
        def __init__(self):
            super().__init__(dimension=4)
            self.model = "bad"

        def embed(self, texts):
            self.calls += 1
            return [[0.1, 0.2] for _ in texts]

    target = tmp_path / "staging" / "bad"
    with pytest.raises(ValueError):
        build_index(_math_units(), target, BadDim(), cache_dir=tmp_path / "cache")
    assert not target.exists()


def test_duplicate_rebuild_uses_embedding_cache_and_no_overwrite(tmp_path):
    from ai.primary.index import build_index, seal_build

    units = _math_units()
    cache = tmp_path / "cache"
    report1, target1, emb1 = _build(tmp_path, units, name="one", cache_dir=cache)
    report2, target2, emb2 = _build(tmp_path, units, name="two", cache_dir=cache)
    assert report1.build_id == report2.build_id
    assert emb2.calls == 0  # cached by model + input text
    releases = tmp_path / "releases_root" / "releases"
    seal_build(target1, releases_root=releases)
    # duplicate seal/rebuild must not overwrite an existing release
    with pytest.raises(FileExistsError):
        seal_build(target2, releases_root=releases)


def test_incomplete_build_and_path_traversal_rejected(tmp_path):
    from ai.primary.index import build_index, verify_build, seal_build
    from ai.primary.release import open_release

    report, target, _ = _build(tmp_path, _math_units(), name="incomplete")
    # remove a required artifact -> verification fails, no seal
    (target / "context.sqlite3").unlink()
    result = verify_build(target)
    assert result["ok"] is False and result["errors"]
    with pytest.raises(ValueError):
        seal_build(target, releases_root=tmp_path / "releases")

    with pytest.raises(ValueError):
        open_release("../escape", root=tmp_path)
    with pytest.raises(ValueError):
        open_release("a/b", root=tmp_path)
    with pytest.raises(ValueError):
        build_index(_math_units(), tmp_path / "staging" / ".." / "out",
                    FakeEmbedder(), cache_dir=tmp_path / "cache")


def test_missing_release_files_refused(tmp_path):
    from ai.primary.index import build_index, seal_build
    from ai.primary.release import open_release

    report, target, _ = _build(tmp_path, _math_units(), name="x")
    release_id = seal_build(target, releases_root=tmp_path / "releases")
    release_dir = tmp_path / "releases" / release_id
    # removing seal.json makes the version unreadable
    (release_dir / "seal.json").unlink()
    with pytest.raises(ValueError):
        open_release(release_id, root=tmp_path)


def test_release_stores_and_reads_book_outline(tmp_path):
    from ai.primary.index import seal_build
    from ai.primary.release import open_release
    from ai.primary.units import Unit, compute_content_hash

    span = {"pdf_page": 8, "printed_page": 2, "order": 0, "bbox": [0.1, 0.1, 0.8, 0.2]}
    raw = "من با دیگران ارتباط برقرار می‌کنم."
    unit = Unit(
        unit_id="s1", parent_id=None, book_id="primary_1405_507",
        education_level="primary", academic_year="1405-1406", grade="5",
        subject_id="social_studies", chapter_id="ch1", lesson_id="ls1",
        section="درس", exercise_no=None, part=None, kind="explanation",
        sequence=0, pdf_page=8, printed_page=2, bbox=span["bbox"], spans=[span],
        figure_ids=[], requires_visual=False, raw_text=raw, search_text=raw,
        source_sha256="c" * 64,
        content_hash=compute_content_hash(raw_text=raw, figure_ids=[], parent_id=None,
                                          kind="explanation", exercise_no=None,
                                          part=None, spans=[span]),
        method="layout_rules", confidence=0.9, review_status="auto",
    )
    report, target, _ = _build(tmp_path, [unit], name="outline507")
    rid = seal_build(target, releases_root=tmp_path / "releases")
    release = open_release(rid, root=tmp_path)
    outline = release.book_outline("primary_1405_507")
    assert len(outline["chapters"]) == 5
    assert outline["chapters"][0]["title"] == "فصل ۱: زندگی با دیگران"
    assert outline["chapters"][0]["from_printed"] == 1
    assert outline["chapters"][0]["lessons"][0]["lesson_id"] == "ls1"
    assert "زندگی با دیگران" in outline["chapters"][0]["lessons"][0].get("chapter_title", outline["chapters"][0]["title"])


def test_build_id_changes_when_outline_changes():
    from ai.primary.index import compute_build_id

    base = compute_build_id([], [], [], "m", 4)
    a = compute_build_id([], [], [], "m", 4,
                         outlines={"b": {"chapters": [{"chapter_id": "ch1", "title": "الف"}]}})
    b = compute_build_id([], [], [], "m", 4,
                         outlines={"b": {"chapters": [{"chapter_id": "ch1", "title": "ب"}]}})
    assert base != a and a != b
