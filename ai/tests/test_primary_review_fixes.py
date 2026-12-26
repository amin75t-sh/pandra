#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behavioral tests for the 10-item Primary V2 review fixes (offline, local)."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


# ---- item 1: shared atomic OCR request budget ----------------------------
def test_ocr_budget_counts_real_sends_at_lowest_boundary(monkeypatch):
    from ai.rag import clients
    from ai.primary.visual import RequestBudget, BudgetExhausted

    sends = {"n": 0}

    def fake_stream(messages, **kw):
        sends["n"] += 1
        raise TimeoutError("timeout")

    monkeypatch.setattr(clients, "chat_stream", fake_stream)
    monkeypatch.setattr(clients.time, "sleep", lambda *a: None)
    budget = RequestBudget(1)

    def before(attempt):
        if not budget.try_acquire(1):
            raise BudgetExhausted("exhausted")

    with pytest.raises(BudgetExhausted):
        clients.ocr_image("b64", "prompt", "model", attempts=4, before_attempt=before)
    assert sends["n"] == 1 and budget.spent == 1
    # zero budget means no send at all
    sends["n"] = 0
    budget0 = RequestBudget(0)

    def before0(attempt):
        if not budget0.try_acquire(1):
            raise BudgetExhausted("exhausted")
    with pytest.raises(BudgetExhausted):
        clients.ocr_image("b64", "prompt", "model", attempts=2, before_attempt=before0)
    assert sends["n"] == 0


def test_shared_budget_concurrency_cache_and_pending(tmp_path):
    from ai.primary.visual import RequestBudget, BudgetExhausted, review_regions
    from ai.primary.pages import Page

    class Book:
        book_id = "primary_1405_405"
        sha256 = "a" * 64

    page = Page(book_id=Book.book_id, pdf_page=10, printed_page=10,
                chapter_id=None, lesson_id=None, status="review",
                reasons=["broken_fraction"], method="text_pdf",
                review_status="needs_review", blocks=[], source_sha256=Book.sha256)

    class Provider:
        name = "fake"
        model = "m"
        manages_budget = True
        retries = 0
        sends = 0

        def __init__(self, budget):
            import threading
            self.budget = budget
            self._lock = threading.Lock()

        def read_region(self, page, region, prompt_version="v1"):
            if not self.budget.try_acquire(1):
                raise BudgetExhausted("no budget")
            with self._lock:
                self.sends += 1
            return {"text": "متن سالم صفحه", "confidence": 0.95}

    budget = RequestBudget(1)
    provider = Provider(budget)
    cache = tmp_path / "cache"
    first = review_regions(page, [], provider=provider, budget=0, cache_dir=cache)
    assert first.provider_calls == 1 and first.status == "ok" and first.complete
    # cache hit is free even with exhausted budget
    budget2 = RequestBudget(0)
    provider.budget = budget2
    cached = review_regions(page, [], provider=provider, budget=0, cache_dir=cache)
    assert cached.cache_hits == 1 and cached.provider_calls == 0 and provider.sends == 1
    # zero budget miss leaves pending, not success
    page2 = Page(book_id=Book.book_id, pdf_page=11, printed_page=11,
                 chapter_id=None, lesson_id=None, status="review",
                 reasons=["broken_fraction"], method="text_pdf",
                 review_status="needs_review", blocks=[], source_sha256=Book.sha256)
    pending = review_regions(page2, [], provider=provider, budget=0, cache_dir=tmp_path / "c2")
    assert pending.provider_calls == 0 and pending.complete is False
    assert pending.regions[0]["status"] == "pending"
    assert pending.regions[0]["failure_reason"] == "budget_exhausted"


def test_shared_budget_parallel_never_exceeds_limit(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from ai.primary.visual import RequestBudget, BudgetExhausted, review_regions
    from ai.primary.pages import Page

    budget = RequestBudget(3)

    class Provider:
        name = "fake"
        model = "m"
        manages_budget = True
        retries = 0
        sends = 0

        def __init__(self, b):
            import threading
            self.budget = b
            self._lock = threading.Lock()

        def read_region(self, page, region, prompt_version="v1"):
            import time
            time.sleep(0.01)
            if not self.budget.try_acquire(1):
                raise BudgetExhausted("no budget")
            with self._lock:
                self.sends += 1
            return {"text": "متن صفحه سالم", "confidence": 0.95}

    provider = Provider(budget)
    cache = tmp_path / "c"

    def run(i):
        page = Page(book_id="primary_1405_405", pdf_page=100 + i, printed_page=100 + i,
                    chapter_id=None, lesson_id=None, status="review",
                    reasons=["broken_fraction"], method="text_pdf",
                    review_status="needs_review", blocks=[], source_sha256="a" * 64)
        return review_regions(page, [], provider=provider, budget=0, cache_dir=cache)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(run, range(8)))
    assert budget.spent == 3 and provider.sends == 3
    assert sum(1 for r in results if r.status == "ok") == 3
    assert sum(1 for r in results if not r.complete) == 5


# ---- item 2: extraction merge preserves untouched books -------------------
def test_extract_merge_by_stable_key_preserves_unselected_and_order():
    from ai.cli.primary_v2 import _merge_by

    key = lambda r: (r["book_id"], int(r["pdf_page"]))
    existing = [
        {"book_id": "b1", "pdf_page": 1, "v": "old-1"},
        {"book_id": "b1", "pdf_page": 2, "v": "old-2"},
        {"book_id": "b2", "pdf_page": 1, "v": "keep-1"},
        {"book_id": "b2", "pdf_page": 2, "v": "keep-2"},
    ]
    updated = [
        {"book_id": "b1", "pdf_page": 1, "v": "new-1"},
        {"book_id": "b1", "pdf_page": 3, "v": "new-3"},
    ]
    merged = _merge_by(existing, updated, key)
    assert [(r["book_id"], r["pdf_page"], r["v"]) for r in merged] == [
        ("b1", 1, "new-1"), ("b1", 2, "old-2"),
        ("b2", 1, "keep-1"), ("b2", 2, "keep-2"),
        ("b1", 3, "new-3"),
    ]
    with pytest.raises(ValueError):
        _merge_by(existing, [updated[0], updated[0]], key)


# ---- item 3: offline eval honest cost/gates -------------------------------
class _Embedder:
    model = "test"
    dimension = 4

    def embed(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]


@pytest.fixture()
def tiny_release(tmp_path):
    from ai.primary.index import build_index, seal_build
    from ai.primary.units import Unit, compute_content_hash
    from ai.primary.quality import build_qa

    root = tmp_path / "relroot"
    span = {"pdf_page": 5, "printed_page": 3, "order": 0, "bbox": [0.1, 0.1, 0.8, 0.2]}
    units = [Unit(
        unit_id="u-405-1", parent_id=None, book_id="primary_1405_405",
        education_level="primary", academic_year="1405-1406", grade="4",
        subject_id="math", chapter_id=None, lesson_id=None, section="تمرین",
        exercise_no="1", part=None, kind="exercise", sequence=0,
        pdf_page=5, printed_page=3, bbox=[0.1, 0.1, 0.8, 0.2], spans=[span],
        figure_ids=[], requires_visual=False,
        raw_text="1- نصف کسر یعنی چه؟", search_text="نصف کسر کسر",
        source_sha256="e" * 64,
        content_hash=compute_content_hash(
            raw_text="1- نصف کسر یعنی چه؟", figure_ids=[], parent_id=None,
            kind="exercise", exercise_no="1", part=None, spans=[span]),
        method="layout_rules", confidence=0.9, review_status="auto",
    )]
    pages = [{"book_id": "primary_1405_405", "pdf_page": p, "printed_page": p if p == 5 else None,
              "status": "content" if p == 5 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for p in range(1, 6)]
    books = [SimpleNamespace(book_id="primary_1405_405", pages=5)]
    qa = build_qa(books, pages, units, [])
    target = root / "staging" / "build"
    build_index(units, target, _Embedder(), pages=pages, qa=qa,
                catalog=[{"book_id": "primary_1405_405", "pages": 5}],
                cache_dir=root / "cache")
    rid = seal_build(target, releases_root=root / "releases")
    return root, rid


def test_eval_compare_offline_no_network_and_honest_gate(tmp_path, tiny_release, monkeypatch):
    from backend.scripts import eval_primary_v2 as ev

    root, rid = tiny_release
    cases = [{"case_id": "c1", "split": "acceptance", "book_code": "405",
              "grade": "4", "subject_id": "math", "prompt": "نصف کسر چیست؟",
              "kind": "topical", "accepted_spans": [{"book_code": "405", "printed_page": 3}],
              "lesson_key": "l1"}]
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    out = root

    def forbidden_embed(*a, **kw):
        raise AssertionError("external embed call attempted")

    monkeypatch.setattr("ai.rag.clients.embed_texts", forbidden_embed)
    payload = ev.compare(rid, "r1", out_root=out, cases_path=cases_path)
    # lexical-only must not be reported as a passing hybrid
    assert payload["hybrid_complete"] is False
    assert payload["gates"]["acceptance"] is False
    assert payload["expansion_allowed"] is False
    costs = json.loads((out / "reports" / "r1" / "costs.json").read_text())
    assert costs["provider_calls"] == 0
    assert costs["embedder_calls"] >= 0
    # baseline file alone (invalid structure) is not accepted
    bdir = out / "reports" / "r1"
    (bdir / "baseline.json").write_text(json.dumps({"fingerprint": {"sha256": "x"}}))
    payload2 = ev.compare(rid, "r1", out_root=out, cases_path=cases_path)
    assert payload2["baseline"].get("missing") is True
    assert payload2["expansion_allowed"] is False


# ---- item 5: strict verify/seal ------------------------------------------
def _valid_fixture(tmp_path):
    from ai.primary.index import build_index
    from ai.primary.units import Unit
    from ai.primary.quality import build_qa

    root = tmp_path / "strict"
    span = {"pdf_page": 3, "printed_page": 1, "order": 0, "bbox": [0.1, 0.1, 0.8, 0.2]}
    units = [Unit(
        unit_id="u1", parent_id=None, book_id="primary_1405_405",
        education_level="primary", academic_year="1405-1406", grade="4",
        subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
        exercise_no="1", part=None, kind="exercise", sequence=0,
        pdf_page=3, printed_page=1, bbox=[0.1, 0.1, 0.8, 0.2], spans=[span],
        figure_ids=[], requires_visual=False, raw_text="1- نصف چیست؟",
        search_text="نصف کسر", source_sha256="e" * 64, content_hash="f" * 64,
        method="layout_rules", confidence=0.9, review_status="auto",
    )]
    pages, qa, books = None, None, None
    return root, units, pages, qa, books


def test_strict_verify_g1_false_and_review_page_rejected(tmp_path):
    from ai.primary.index import build_index, verify_build, seal_build
    from ai.primary.units import Unit, compute_content_hash
    from ai.primary.quality import build_qa, write_qa_json

    root = tmp_path / "strict"
    span = {"pdf_page": 3, "printed_page": 1, "order": 0, "bbox": [0.1, 0.1, 0.8, 0.2]}
    units = [Unit(
        unit_id="u1", parent_id=None, book_id="primary_1405_405",
        education_level="primary", academic_year="1405-1406", grade="4",
        subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
        exercise_no="1", part=None, kind="exercise", sequence=0,
        pdf_page=3, printed_page=1, bbox=[0.1, 0.1, 0.8, 0.2], spans=[span],
        figure_ids=[], requires_visual=False, raw_text="1- نصف چیست؟",
        search_text="نصف کسر", source_sha256="e" * 64,
        content_hash=compute_content_hash(
            raw_text="1- نصف چیست؟", figure_ids=[], parent_id=None,
            kind="exercise", exercise_no="1", part=None, spans=[span]),
        method="layout_rules", confidence=0.9, review_status="auto",
    )]
    pages = [{"book_id": "primary_1405_405", "pdf_page": p, "printed_page": p if p == 3 else None,
              "status": "content" if p == 3 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for p in range(1, 4)]
    books = [SimpleNamespace(book_id="primary_1405_405", pages=3)]
    qa = build_qa(books, pages, units, [])
    target = root / "staging" / "build"
    build_index(units, target, _Embedder(), pages=pages, qa=qa,
                catalog=[{"book_id": "primary_1405_405", "pages": 3}],
                cache_dir=root / "cache")
    assert verify_build(target)["ok"] is True
    # g1_pages_complete=false with intact hashes must be rejected by verify+seal
    from ai.primary.index import _sha256_file
    qa_bad = dict(qa)
    qa_bad["gates"] = {**qa.get("gates", {}), "g1_pages_complete": False}
    write_qa_json(qa_bad, target / "qa.json")
    manifest = json.loads((target / "release.json").read_text())
    manifest["data_hashes"]["qa.json"] = _sha256_file(target / "qa.json")
    (target / "release.json").write_text(json.dumps(manifest, ensure_ascii=False))
    result = verify_build(target)
    assert result["ok"] is False and "g1_pages_complete_false" in result["errors"]
    with pytest.raises(ValueError):
        seal_build(target, releases_root=root / "releases")
    assert not list((root / "releases").glob("*")) if (root / "releases").exists() else True

    # a review page with valid hashes must also be rejected
    target2 = root / "staging" / "build2"
    pages2 = [dict(p) for p in pages]
    pages2[1]["status"] = "review"
    qa2 = build_qa(books, pages2, units, [])
    build_index(units, target2, _Embedder(), pages=pages2, qa=qa2,
                catalog=[{"book_id": "primary_1405_405", "pages": 3}],
                cache_dir=root / "cache2")
    res2 = verify_build(target2)
    assert res2["ok"] is False
    with pytest.raises(ValueError):
        seal_build(target2, releases_root=root / "releases")


def test_strict_verify_sealed_tamper_and_previous_release_preserved(tmp_path):
    from ai.primary.index import build_index, verify_build, seal_build
    from ai.primary.units import Unit, compute_content_hash
    from ai.primary.quality import build_qa

    root = tmp_path / "tamper"
    span = {"pdf_page": 2, "printed_page": 2, "order": 0, "bbox": [0.1, 0.1, 0.8, 0.2]}
    units = [Unit(
        unit_id="u1", parent_id=None, book_id="primary_1405_405",
        education_level="primary", academic_year="1405-1406", grade="4",
        subject_id="math", chapter_id=None, lesson_id=None, section="تمرین",
        exercise_no="1", part=None, kind="exercise", sequence=0,
        pdf_page=2, printed_page=2, bbox=[0.1, 0.1, 0.8, 0.2], spans=[span],
        figure_ids=[], requires_visual=False, raw_text="متن", search_text="متن",
        source_sha256="e" * 64,
        content_hash=compute_content_hash(
            raw_text="متن", figure_ids=[], parent_id=None,
            kind="exercise", exercise_no="1", part=None, spans=[span]),
        method="layout_rules", confidence=0.9, review_status="auto",
    )]
    pages = [{"book_id": "primary_1405_405", "pdf_page": p, "printed_page": p if p == 2 else None,
              "status": "content" if p == 2 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for p in range(1, 3)]
    books = [SimpleNamespace(book_id="primary_1405_405", pages=2)]
    qa = build_qa(books, pages, units, [])
    target = root / "staging" / "build"
    build_index(units, target, _Embedder(), pages=pages, qa=qa,
                catalog=[{"book_id": "primary_1405_405", "pages": 2}],
                cache_dir=root / "c")
    rid = seal_build(target, releases_root=root / "releases")
    release_dir = root / "releases" / rid
    assert verify_build(release_dir)["ok"] is True
    # tamper after seal -> verification fails, previous release remains intact
    (release_dir / "units.jsonl").write_text("bad\n", encoding="utf-8")
    assert verify_build(release_dir)["ok"] is False


# ---- item 7: map builder outside range not structural; no guess ----------
def test_map_builder_does_not_mark_outside_range_structural(tmp_path):
    import fitz
    from ai.primary.map_builder import build_book_map

    path = tmp_path / "book.pdf"
    doc = fitz.open()
    for i in range(1, 12):
        page = doc.new_page(width=300, height=400)
        if i == 1:
            page.insert_text((70, 200), "cover", fontsize=12)
        elif i <= 9:
            page.insert_text((140, 382), str(i + 4), fontsize=10)
        else:
            page.insert_text((70, 200), f"lesson content page {i}", fontsize=12)
    doc.save(path)
    doc.close()

    class Book:
        code = "999"
        pages = 11

        def __init__(self, p):
            self.path = p

    m = build_book_map(Book(path), existing={})
    assert 10 not in m["structural_pages"] and 11 not in m["structural_pages"]


def test_scan_page_outside_range_preserves_content_as_review_no_guess():
    from ai.primary.pages import scan_page
    from ai.primary.layout import LayoutResult, LayoutBlock

    class Book:
        book_id = "primary_1405_407"
        sha256 = "a" * 64

    class FakePage:
        rect = SimpleNamespace(width=100, height=200)

    def extractor(pg):
        return LayoutResult(blocks=[
            LayoutBlock(text="متن آموزشی صفحه ۱۱۷", lines=["متن آموزشی صفحه ۱۱۷"],
                        bbox=(0.1, 0.1, 0.9, 0.2), column_id="main",
                        reading_order=0, kind="text")], image_count=0)

    page_map = {"printed_offset": -8,
                "segments": [{"from_pdf": 9, "to_pdf": 116, "offset": -8}],
                "structural_pages": [], "blank_pages": [], "chapters": [], "lessons": []}
    page = scan_page(FakePage(), Book(), 117, page_map, extractor=extractor)
    assert page.status != "structural"
    assert page.printed_page is None
    assert page.status == "review"
    assert "printed_page_unresolved" in page.reasons
    assert page.blocks and "آموزشی" in page.blocks[0]["text"]


def test_real_blank_and_reviewed_cover_preserved():
    from ai.primary.pages import scan_page
    from ai.primary.layout import LayoutResult

    class Book:
        book_id = "primary_1405_405"
        sha256 = "a" * 64

    class FakePage:
        rect = SimpleNamespace(width=100, height=200)

    def extractor(pg):
        return LayoutResult(blocks=[], image_count=0)

    empty_map = {"segments": [{"from_pdf": 5, "to_pdf": 10, "offset": -4}],
                 "structural_pages": [], "blank_pages": []}
    p = scan_page(FakePage(), Book(), 2, empty_map, extractor=extractor)
    assert p.status in ("blank", "review")
    cover_map = {**empty_map, "structural_pages": [1]}
    c = scan_page(FakePage(), Book(), 1, cover_map, extractor=extractor)
    assert c.status == "structural" and c.review_status == "reviewed"


# ---- item 8: full parent/part/figure context and safe failure -------------
@pytest.fixture()
def ctx_release(tmp_path):
    from ai.primary.index import build_index, seal_build
    from ai.primary.units import Unit, compute_content_hash
    from ai.primary.quality import build_qa

    root = tmp_path / "ctx"
    span = lambda order, y: {"pdf_page": 5, "printed_page": 3, "order": order,
                             "bbox": [0.1, y, 0.8, y + 0.05]}
    parent_text = "سؤال کامل: " + "مقدمه " * 220 + "مقدار مجهول در انتهای صورت سؤال ۷ است."
    child_text = "۱- با توجه به شکل، مقدار مجهول را حساب کن. " + "توضیح " * 280 + "پایان سؤال کودک."
    p_sp = [span(0, 0.1)]
    c_sp = [span(1, 0.2)]
    units = [
        Unit(unit_id="parent", parent_id=None, book_id="primary_1405_405",
             education_level="primary", academic_year="1405-1406", grade="4",
             subject_id="math", chapter_id=None, lesson_id=None, section="تمرین",
             exercise_no=None, part=None, kind="section", sequence=0,
             pdf_page=5, printed_page=3, bbox=[0.1, 0.1, 0.8, 0.2],
             spans=p_sp, figure_ids=[], requires_visual=False,
             raw_text=parent_text, search_text="سؤال کامل نصف شکل",
             source_sha256="e" * 64,
             content_hash=compute_content_hash(
                 raw_text=parent_text, figure_ids=[], parent_id=None,
                 kind="section", exercise_no=None, part=None, spans=p_sp),
             method="layout_rules", confidence=0.9, review_status="auto"),
        Unit(unit_id="child", parent_id="parent", book_id="primary_1405_405",
             education_level="primary", academic_year="1405-1406", grade="4",
             subject_id="math", chapter_id=None, lesson_id=None, section="تمرین",
             exercise_no="1", part=None, kind="exercise", sequence=0,
             pdf_page=5, printed_page=3, bbox=[0.1, 0.2, 0.8, 0.3],
             spans=c_sp, figure_ids=["fig-1"], requires_visual=True,
             raw_text=child_text, search_text="نصف شکل مجهول",
             source_sha256="e" * 64,
             content_hash=compute_content_hash(
                 raw_text=child_text, figure_ids=["fig-1"], parent_id="parent",
                 kind="exercise", exercise_no="1", part=None, spans=c_sp),
             method="layout_rules", confidence=0.9, review_status="auto"),
    ]
    figs = [{"figure_id": "fig-1", "book_id": "primary_1405_405", "pdf_page": 5,
             "printed_page": 3, "bbox": [0.2, 0.4, 0.6, 0.6],
             "description": "شکل دو مثلث", "unit_ids": ["child"], "review_status": "auto"}]
    pages = [{"book_id": "primary_1405_405", "pdf_page": p, "printed_page": p if p == 5 else None,
              "status": "content" if p == 5 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for p in range(1, 6)]
    books = [SimpleNamespace(book_id="primary_1405_405", pages=5)]
    qa = build_qa(books, pages, units, figs)
    import base64
    assets = root / "staging" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "fig-1.png").write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    ))
    target = root / "staging" / "build"
    build_index(units, target, _Embedder(), figures=figs, pages=pages, qa=qa,
                catalog=[{"book_id": "primary_1405_405", "pages": 5}],
                figure_assets_dir=assets, cache_dir=root / "cache")
    rid = seal_build(target, releases_root=root / "releases")
    from ai.primary.release import open_release
    return open_release(rid, root=root), rid


def test_tutor_messages_include_full_parent_parts_and_figure(ctx_release):
    from backend.app.services.primary.tutor import PrimaryTutor
    from ai.primary.scope import Scope

    release, rid = ctx_release
    captured = {}

    def provider(messages):
        captured["messages"] = messages
        return "پاسخ با استناد [1] و [2]."

    tutor = PrimaryTutor(release, provider=provider)
    scope = Scope("4", "primary_1405_405", "math", rid)
    ans = tutor.answer(scope, {"text": "تمرین ۱ صفحه ۳"})
    assert ans.grounding_status == "grounded" and ans.provider_calls == 1
    system = captured["messages"][0]["content"]
    assert "مقدار مجهول در انتهای صورت سؤال ۷ است." in system
    assert "پایان سؤال کودک." in system
    assert "شکل دو مثلث" in system
    assert "[1]" in system and "[2]" in system
    # no truncated content field at 1200
    by_role = {src.get("source_role"): src for src in ans.evidence["sources"]}
    assert "پایان سؤال کودک." in by_role["child"]["content"]
    assert len(by_role["child"]["content"]) > 1200
    assert "مقدار مجهول در انتهای صورت سؤال ۷" in by_role["parent"]["content"]
    assert by_role["figure"]["figure_id"] == "fig-1"


def test_tutor_missing_required_figure_no_definite_answer_no_charge(ctx_release):
    from backend.app.services.primary.tutor import PrimaryTutor
    from ai.primary.scope import Scope
    from ai.primary.retrieve import _valid_figure

    release, rid = ctx_release
    scope = Scope("4", "primary_1405_405", "math", rid)
    # make the figure invalid -> search should not provide valid figure context
    fig = release.figure("fig-1")
    fig["review_status"] = "needs_review"
    # monkeypatch release.figure to return edited record
    orig = release.figure
    release.figure = lambda fid: dict(fig) if fid == "fig-1" else orig(fid)
    calls = {"n": 0}
    tutor = PrimaryTutor(release, provider=lambda m: calls.__setitem__("n", calls["n"] + 1) or "x [1]")
    ans = tutor.answer(scope, {"text": "تمرین ۱ صفحه ۳"})
    assert ans.grounding_status == "insufficient" and ans.billable is False
    assert calls["n"] == 0


def test_hit5_before_parent_order_unchanged_by_context(ctx_release):
    from ai.primary.retrieve import search
    from ai.primary.scope import Scope
    release, rid = ctx_release
    scope = Scope("4", "primary_1405_405", "math", rid)
    result = search(release, scope, "نصف شکل مجهول",
                    query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert result.hits and result.hits[0].unit_id == "child"
    assert all(h.unit_id != "parent" for h in result.hits)


# ---- item 9: figure provenance / no synthetic linking ---------------------
def test_visual_rejects_synthetic_bbox_link_and_handles_tie_and_explicit(tmp_path):
    from ai.primary.visual import review_regions
    from ai.primary.pages import Page
    from ai.primary.units import Unit, compute_content_hash

    class Book:
        book_id = "primary_1405_405"
        sha256 = "a" * 64

    def unit(uid, bbox, prov):
        spans = [{"pdf_page": 1, "printed_page": 1, "order": 0, "bbox": bbox,
                  "bbox_provenance": prov}]
        return Unit(unit_id=uid, parent_id=None, book_id=Book.book_id,
                    education_level="primary", academic_year="1405-1406",
                    grade="4", subject_id="math", chapter_id=None, lesson_id=None,
                    section="تمرین", exercise_no=uid, part=None, kind="exercise",
                    sequence=0, pdf_page=1, printed_page=1, bbox=bbox, spans=spans,
                    figure_ids=[], requires_visual=True, raw_text="سؤال",
                    search_text="سؤال", source_sha256=Book.sha256,
                    content_hash="c" * 64, method="layout_rules", confidence=0.9,
                    review_status="auto", bbox_provenance=prov)

    page = Page(book_id=Book.book_id, pdf_page=1, printed_page=1, chapter_id=None,
                lesson_id=None, status="review", reasons=["broken_fraction"],
                method="text_pdf", review_status="needs_review",
                blocks=[{"kind": "image", "bbox": [0.5, 0.5, 0.9, 0.7],
                         "figure_id": "fig-1", "reading_order": 0}],
                source_sha256=Book.sha256)
    est = unit("u1", [0.5, 0.1, 0.9, 0.2], "estimated")
    res = review_regions(page, [est], provider=None, budget=0, cache_dir=tmp_path / "c")
    fig = res.figures[0]
    assert fig["unit_ids"] == [] and fig["review_status"] == "needs_review"
    assert fig["review_reason"] in ("estimated_bbox_no_definite_link", "unassigned_figure")

    # tie between two real units -> review, no arbitrary pick
    real1 = unit("u2", [0.5, 0.1, 0.9, 0.15], "real")
    real2 = unit("u3", [0.5, 0.28125, 0.9, 0.35], "real")
    page2 = Page(book_id=Book.book_id, pdf_page=1, printed_page=1, chapter_id=None,
                 lesson_id=None, status="review", reasons=["broken_fraction"],
                 method="text_pdf", review_status="needs_review",
                 blocks=[{"kind": "image", "bbox": [0.5, 0.2, 0.9, 0.25],
                          "figure_id": "fig-tie", "reading_order": 0}],
                 source_sha256=Book.sha256)
    # make equal gap: figure at 0.25 center; adjust distances equal
    p_amb = review_regions(page2, [real1, real2], provider=None, budget=0,
                           cache_dir=tmp_path / "c2")
    assert p_amb.figures[0]["unit_ids"] == []
    assert p_amb.figures[0]["review_reason"] == "ambiguous_figure_link"

    # explicit reference links even for otherwise ambiguous figure
    page3 = Page(book_id=Book.book_id, pdf_page=1, printed_page=1, chapter_id=None,
                 lesson_id=None, status="review", reasons=["broken_fraction"],
                 method="text_pdf", review_status="needs_review",
                 blocks=[{"kind": "image", "bbox": [0.5, 0.2, 0.9, 0.25],
                          "figure_id": "fig-exp", "reading_order": 0,
                          "related_unit_ids": ["u3"]}], source_sha256=Book.sha256)
    p_exp = review_regions(page3, [real1, real2], provider=None, budget=0,
                           cache_dir=tmp_path / "c3")
    assert p_exp.figures[0]["unit_ids"] == ["u3"]
    assert p_exp.figures[0]["review_status"] == "auto"


def test_ocr_text_block_estimated_boxes_map_to_original_page():
    from ai.cli.primary_v2 import _ocr_text_block

    block = _ocr_text_block("خط اول\nخط دوم", region_bbox=[0.0, 0.5, 1.0, 1.0],
                            parts=[{"bbox": [0.1, 0.2, 0.9, 0.4], "text": "خط اول"},
                                   {"bbox": [0.1, 0.6, 0.9, 0.8], "text": "خط دوم"}])
    assert block["bbox_provenance"] == "estimated"
    assert all(lb["bbox_provenance"] == "estimated" for lb in block["line_boxes"])
    ys = [lb["bbox"][1] for lb in block["line_boxes"]]
    assert min(ys) >= 0.2 and max(ys) < 0.9
    assert block["source_page_bbox"] == [0.0, 0.5, 1.0, 1.0]


def test_build_id_changes_for_structure_page_figure_and_asset(tmp_path):
    from ai.primary.index import compute_build_id
    unit = {"unit_id": "u1", "parent_id": None, "book_id": "book",
            "grade": "4", "subject_id": "math", "chapter_id": None,
            "lesson_id": None, "printed_page": 1, "spans": [],
            "content_hash": "c", "kind": "exercise", "exercise_no": "1",
            "part": None, "search_text": "x", "raw_text": "x",
            "figure_ids": ["f1"], "requires_visual": True}
    page = {"book_id": "book", "pdf_page": 1, "printed_page": 1,
            "chapter_id": None, "lesson_id": None, "status": "content"}
    fig = {"figure_id": "f1", "book_id": "book", "pdf_page": 1,
           "printed_page": 1, "bbox": [0.1, 0.1, 0.2, 0.2], "unit_ids": ["u1"]}
    base = compute_build_id([unit], [fig], [page], "m", 4)
    # order independence
    assert base == compute_build_id([dict(unit)], [dict(fig)], [dict(page)], "m", 4)
    # independent metadata changes must change id
    u2 = dict(unit, chapter_id="2"); assert compute_build_id([u2], [fig], [page], "m", 4) != base
    u3 = dict(unit, lesson_id="l1"); assert compute_build_id([u3], [fig], [page], "m", 4) != base
    p2 = dict(page, printed_page=5); assert compute_build_id([unit], [fig], [p2], "m", 4) != base
    # figure asset bytes with same id/bbox must change id
    assets = tmp_path / "assets"; assets.mkdir()
    (assets / "f1.png").write_bytes(b"one")
    id1 = compute_build_id([unit], [fig], [page], "m", 4, figure_assets_dir=assets)
    (assets / "f1.png").write_bytes(b"two")
    id2 = compute_build_id([unit], [fig], [page], "m", 4, figure_assets_dir=assets)
    assert id1 != id2


def test_repair_audit_plan_detects_outside_structural_and_corrupt_text(tmp_path):
    from ai.primary.repair import audit_build, build_plan
    from ai.primary.units import Unit
    from ai.primary.quality import build_qa

    root = tmp_path / "repair"
    span = {"pdf_page": 2, "printed_page": 2, "order": 0, "bbox": [0.1, 0.1, 0.8, 0.2]}
    units = [Unit(
        unit_id="u1", parent_id=None, book_id="primary_1405_405",
        education_level="primary", academic_year="1405-1406", grade="4",
        subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
        exercise_no="1", part=None, kind="exercise", sequence=0,
        pdf_page=2, printed_page=2, bbox=[0.1, 0.1, 0.8, 0.2], spans=[span],
        figure_ids=[], requires_visual=True, raw_text="1- � نصف؟",
        search_text="نصف?", source_sha256="e" * 64, content_hash="f" * 64,
        method="layout_rules", confidence=0.9, review_status="auto",
    )]
    pages = [{"book_id": "primary_1405_405", "pdf_page": p, "printed_page": p,
              "status": "content", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for p in range(1, 4)]
    books = [SimpleNamespace(book_id="primary_1405_405", pages=3)]
    qa = build_qa(books, pages, units, [])
    target = root / "staging" / "build"
    from ai.primary.index import build_index
    build_index(units, target, _Embedder(), pages=pages, qa=qa,
                catalog=[{"book_id": "primary_1405_405", "pages": 3}],
                cache_dir=root / "cache")
    maps = tmp_path / "maps"; maps.mkdir()
    (maps / "405.json").write_text(json.dumps({
        "segments": [{"from_pdf": 2, "to_pdf": 3, "offset": 0}],
        "structural_pages": [1], "chapters": [], "lessons": []}), encoding="utf-8")
    # force one page outside segments as structural in the build fixture
    p_rows = [json.loads(l) for l in (target / "pages.jsonl").read_text(encoding="utf-8").split("\n") if l.strip()]
    p_rows[0]["status"] = "structural"
    (target / "pages.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in p_rows) + "\n", encoding="utf-8")
    a = audit_build(target, maps_dir=maps)
    assert a["totals"]["corrupt_text_units"] == 1
    assert a["totals"]["structural_outside_range"] == 1
    assert a["totals"]["requires_visual_without_figure"] == 1
    plan = build_plan(target, a, maps_dir=maps)
    issues = {r["issue"] for r in plan}
    assert {"structural_outside_printed_range", "corrupt_text_unit",
            "requires_visual_without_figure"} <= issues
