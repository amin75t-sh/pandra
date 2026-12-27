#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Round 3 regression tests: strict verify/seal invariants and missing-figure guard."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai.primary.index import build_index, seal_build, verify_build
from ai.primary.quality import build_qa
from ai.primary.release import open_release
from ai.primary.retrieve import search
from ai.primary.scope import Scope
from ai.primary.units import Unit, compute_content_hash


class _FakeEmbedder:
    model = "bge-m3"
    dimension = 4

    def embed(self, texts):
        return [[0.25, 0.25, 0.25, 0.25] for _ in texts]


def _make_unit(*, uid, parent_id, book_id="primary_1405_304", grade="3",
               subject_id="writing", kind="exercise", section="تمرین",
               exercise_no="1", pdf_page=1, printed_page=1, order=0, seq=0,
               raw_text="۱ـ متن تمرین سالم", figure_ids=None,
               requires_visual=False, spans=None, content_hash=None):
    fig_ids = sorted(figure_ids or [])
    if spans is None:
        spans = [{
            "pdf_page": pdf_page,
            "printed_page": printed_page,
            "order": order,
            "bbox": [0.1, 0.1, 0.9, 0.25],
            "bbox_provenance": "real",
        }]
    chash = content_hash if content_hash is not None else compute_content_hash(
        raw_text=raw_text, figure_ids=fig_ids, parent_id=parent_id,
        kind=kind, exercise_no=exercise_no, part=None, spans=spans,
    )
    return Unit(
        unit_id=uid, parent_id=parent_id, book_id=book_id,
        education_level="primary", academic_year="1405-1406",
        grade=grade, subject_id=subject_id, chapter_id="ch1", lesson_id="ls1",
        section=section, exercise_no=exercise_no, part=None, kind=kind,
        sequence=seq, pdf_page=pdf_page, printed_page=printed_page,
        bbox=[0.1, 0.1, 0.9, 0.25], spans=spans, figure_ids=fig_ids,
        requires_visual=requires_visual, raw_text=raw_text,
        search_text=f"{section} {raw_text}", source_sha256="a" * 64,
        content_hash=chash, method="layout_rules", confidence=0.95,
        review_status="auto", bbox_provenance="real",
    )


def _page(book_id, pdf_page, printed_page=None, status="content", text="تمرین واقعی"):
    blocks = []
    if status == "content" and text:
        blocks = [{
            "kind": "text", "text": text, "lines": [text],
            "bbox": [0.1, 0.1, 0.9, 0.25], "reading_order": 0,
            "bbox_provenance": "real",
            "line_boxes": [{"text": text, "bbox": [0.1, 0.1, 0.9, 0.25],
                            "bbox_provenance": "real"}],
        }]
    return {
        "book_id": book_id, "pdf_page": pdf_page,
        "printed_page": printed_page if printed_page is not None else pdf_page,
        "chapter_id": "ch1", "lesson_id": "ls1",
        "status": status, "reasons": [], "method": "text_pdf",
        "review_status": "auto", "blocks": blocks, "source_sha256": "a" * 64,
    }


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_uncovered_content_page_blocks_verify_and_seal_fn_and_cli(tmp_path):
    """A content page with valid pages.jsonl and g1_review_pages=0 but zero
    covering child spans MUST fail verify_build, seal_build, and CLI commands."""
    book_id = "primary_1405_304"
    pages = [
        _page(book_id, 1, 1, "content", "تمرین صفحه یک"),
        _page(book_id, 2, 2, "content", "تمرین گمشده صفحه دو"),  # uncovered!
        _page(book_id, 3, 3, "content", "تمرین صفحه سه"),
    ]
    p1 = _make_unit(uid="p1", parent_id=None, kind="section", exercise_no=None,
                    pdf_page=1, printed_page=1, seq=0, raw_text="تمرین\n۱ـ صفحه یک")
    c1 = _make_unit(uid="c1", parent_id="p1", kind="exercise", exercise_no="1",
                    pdf_page=1, printed_page=1, seq=1, raw_text="۱ـ صفحه یک")
    p3 = _make_unit(uid="p3", parent_id=None, kind="section", exercise_no=None,
                    pdf_page=3, printed_page=3, seq=2, raw_text="تمرین\n۱ـ صفحه سه")
    c3 = _make_unit(uid="c3", parent_id="p3", kind="exercise", exercise_no="1",
                    pdf_page=3, printed_page=3, seq=3, raw_text="۱ـ صفحه سه")
    units = [p1, c1, p3, c3]
    books = [SimpleNamespace(book_id=book_id, pages=3)]
    qa = build_qa(books, pages, units, [])
    assert qa["gates"]["g1_review_pages"] == 0

    out_root = tmp_path / "primary_v2"
    run_id = "uncovered-case"
    target = out_root / "staging" / run_id / "build"
    build_index(
        units, target, _FakeEmbedder(), figures=[], pages=pages,
        catalog=[{"book_id": book_id, "pages": 3}], qa=qa,
        cache_dir=tmp_path / "cache",
    )

    ver = verify_build(target, check_retrieval=False)
    assert ver["ok"] is False, f"expected verify failure on uncovered page, got: {ver}"
    assert any("uncovered_content_page" in e for e in ver["errors"]), ver["errors"]

    with pytest.raises(ValueError):
        seal_build(target, out_root / "releases")

    # CLI verify and seal must also fail
    proc_v = subprocess.run(
        [sys.executable, "-m", "ai.cli.primary_v2", "verify",
         "--run-id", run_id, "--out-root", str(out_root)],
        cwd=str(_repo_root()), capture_output=True, text=True, timeout=60,
    )
    assert proc_v.returncode != 0, proc_v.stdout
    proc_s = subprocess.run(
        [sys.executable, "-m", "ai.cli.primary_v2", "seal",
         "--run-id", run_id, "--out-root", str(out_root)],
        cwd=str(_repo_root()), capture_output=True, text=True, timeout=60,
    )
    assert proc_s.returncode != 0, proc_s.stdout
    assert not (out_root / "releases").exists() or not list((out_root / "releases").iterdir())


def test_verify_rejects_orphan_parent_bad_hash_and_asymmetric_or_outside_figure(tmp_path):
    """Real-record checks: orphan parent, stale content_hash, asymmetric or
    outside-span figure link must all fail verify_build."""
    book_id = "primary_1405_403"
    pages = [_page(book_id, 1, 1, "content", "صفحه ۱"), _page(book_id, 2, 2, "content", "صفحه ۲")]

    p1 = _make_unit(uid="p1", parent_id=None, book_id=book_id, grade="4", subject_id="farsi",
                    kind="section", exercise_no=None, pdf_page=1, printed_page=1, seq=0, raw_text="متن ۱")
    c1 = _make_unit(uid="c1", parent_id="p1", book_id=book_id, grade="4", subject_id="farsi",
                    kind="exercise", exercise_no="1", pdf_page=1, printed_page=1, seq=1,
                    raw_text="۱ـ متن ۱", figure_ids=["fig-outside"], content_hash="0" * 64)
    p2 = _make_unit(uid="p2", parent_id=None, book_id=book_id, grade="4", subject_id="farsi",
                    kind="section", exercise_no=None, pdf_page=2, printed_page=2, seq=2, raw_text="متن ۲")
    c2 = _make_unit(uid="c2", parent_id="p2", book_id=book_id, grade="4", subject_id="farsi",
                    kind="exercise", exercise_no="2", pdf_page=2, printed_page=2, seq=3, raw_text="۲ـ متن ۲")
    orphan = _make_unit(uid="p_orphan", parent_id=None, book_id=book_id, grade="4", subject_id="farsi",
                        kind="section", exercise_no=None, pdf_page=2, printed_page=2, seq=4, raw_text="والد یتیم")

    # fig-outside is on pdf_page=2 but linked to c1 on pdf_page=1; also asymmetric fig-asym
    figs = [
        {"figure_id": "fig-outside", "book_id": book_id, "pdf_page": 2, "printed_page": 2,
         "bbox": [0.1, 0.3, 0.5, 0.6], "unit_ids": ["c1"], "review_status": "auto"},
        {"figure_id": "fig-asym", "book_id": book_id, "pdf_page": 2, "printed_page": 2,
         "bbox": [0.5, 0.3, 0.9, 0.6], "unit_ids": ["c2"], "review_status": "auto"},
    ]
    books = [SimpleNamespace(book_id=book_id, pages=2)]
    qa = build_qa(books, pages, [p1, c1, p2, c2, orphan], figs)
    target = tmp_path / "staging" / "bad-records" / "build"
    build_index([p1, c1, p2, c2, orphan], target, _FakeEmbedder(), figures=figs,
                pages=pages, catalog=[{"book_id": book_id, "pages": 2}], qa=qa,
                cache_dir=tmp_path / "cache")
    ver = verify_build(target, check_retrieval=False)
    assert ver["ok"] is False
    joined = "\n".join(ver["errors"])
    assert "orphan_parent" in joined, ver["errors"]
    assert "content_hash_mismatch" in joined, ver["errors"]
    assert "figure_link_outside_span" in joined, ver["errors"]
    assert "figure_link_asymmetric" in joined, ver["errors"]


def test_unlinked_required_figure_blocks_definite_answer_and_charge(tmp_path):
    """When a matched unit requires a visual figure and has no valid linked
    figure, retrieval must not return action='answer' and tutor must not call
    the LLM, emit a definite answer, or bill/charge the user."""
    from backend.app.services.primary.tutor import PrimaryTutor

    book_id = "primary_1405_504"
    pages = [_page(book_id, 46, 42, "content", "تمرین ۱ با توجه به تصویر بنویس")]
    # Make pages 1..45 structural so only 46 is content
    all_pages = [_page(book_id, p, None, "structural", "") for p in range(1, 46)] + pages
    parent = _make_unit(
        uid="p46", parent_id=None, book_id=book_id, grade="5", subject_id="writing",
        kind="section", exercise_no=None, pdf_page=46, printed_page=42, seq=0,
        raw_text="تمرین\n۱ـ با توجه به تصویر، دو بند بنویس.", requires_visual=True,
    )
    child = _make_unit(
        uid="c46", parent_id="p46", book_id=book_id, grade="5", subject_id="writing",
        kind="exercise", exercise_no="1", pdf_page=46, printed_page=42, seq=1,
        raw_text="۱ـ با توجه به تصویر، دو بند بنویس.", figure_ids=[], requires_visual=True,
    )
    books = [SimpleNamespace(book_id=book_id, pages=46)]
    qa = build_qa(books, all_pages, [parent, child], [])
    root = tmp_path / "v2"
    target = root / "staging" / "unlinked-fig"
    build_index([parent, child], target, _FakeEmbedder(), figures=[],
                pages=all_pages, catalog=[{"book_id": book_id, "pages": 46}],
                qa=qa, cache_dir=tmp_path / "cache")
    rid = seal_build(target, root / "releases")
    rel = open_release(rid, root=root)
    scope = Scope(grade="5", book_id=book_id, subject_id="writing", release_id=rid)

    # 1. Direct retrieval path must refuse definite answer
    res = search(rel, scope, "تمرین ۱ صفحه ۴۲", query_embedder=lambda _: [0.25] * 4)
    assert res.action == "insufficient", f"expected insufficient, got {res.action} ({res.reason})"
    assert "missing_required_figure" in str(res.reason or "")

    # 2. Tutor answer path must not call model or charge
    calls = {"n": 0}

    def _forbidden_llm(messages):
        calls["n"] += 1
        return "پاسخ قطعی [1]."

    tutor = PrimaryTutor(rel, provider=_forbidden_llm)
    ans = tutor.answer(scope, {"text": "تمرین ۱ صفحه ۴۲"})
    assert ans.grounding_status == "insufficient"
    assert ans.billable is False
    assert ans.charged == 0
    assert ans.provider_calls == 0
    assert calls["n"] == 0

    # 3. Streaming path must enforce the exact same guard
    frames = list(tutor.stream(scope, {"text": "تمرین ۱ صفحه ۴۲"}))
    done = [f for f in frames if f.get("event") == "done"][-1]
    assert done["answer"]["grounding_status"] == "insufficient"
    assert done["answer"]["billable"] is False
    assert done["answer"]["charged"] == 0
    assert calls["n"] == 0


_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_verify_rejects_corrupt_parent_text_and_missing_linked_figure_png(tmp_path):
    """verify_build must reject corrupt text on parent units as well as missing
    PNG asset files for linked figures."""
    book_id = "primary_1405_405"
    pages = [_page(book_id, 1, 1, "content", "تمرین سالم")]
    parent = _make_unit(
        uid="p_corrupt", parent_id=None, book_id=book_id, grade="4", subject_id="math",
        kind="section", exercise_no=None, pdf_page=1, printed_page=1, seq=0,
        raw_text="تمرین\nسطر خراب \ufffd والد",
    )
    child = _make_unit(
        uid="c_clean", parent_id="p_corrupt", book_id=book_id, grade="4", subject_id="math",
        kind="exercise", exercise_no="1", pdf_page=1, printed_page=1, seq=1,
        raw_text="۱ـ متن سالم فرزند", figure_ids=["fig-missing-png"], requires_visual=True,
    )
    figs = [{
        "figure_id": "fig-missing-png", "book_id": book_id, "pdf_page": 1, "printed_page": 1,
        "bbox": [0.1, 0.3, 0.5, 0.6], "unit_ids": ["c_clean"], "review_status": "auto",
    }]
    books = [SimpleNamespace(book_id=book_id, pages=1)]
    qa = build_qa(books, pages, [parent, child], figs)
    target = tmp_path / "staging" / "bad-parent-and-asset" / "build"
    build_index(
        [parent, child], target, _FakeEmbedder(), figures=figs, pages=pages,
        catalog=[{"book_id": book_id, "pages": 1}], qa=qa, cache_dir=tmp_path / "cache",
    )
    ver = verify_build(target, check_retrieval=False)
    assert ver["ok"] is False
    joined = "\n".join(ver["errors"])
    assert "unresolved_corrupt_text: p_corrupt" in joined, ver["errors"]
    assert "missing_figure_asset: fig-missing-png" in joined, ver["errors"]


def test_retrieval_accepts_figure_on_later_span_page(tmp_path):
    """A linked figure on a non-start page within the unit's real spans MUST be
    accepted by retrieval and expose its verified PNG path."""
    import base64

    book_id = "primary_1405_305"
    pages = [_page(book_id, p, None, "structural", "") for p in range(1, 8)] + [
        _page(book_id, 8, 8, "content", "تمرین صفحه ۸ ادامه در ۹"),
        _page(book_id, 9, 9, "content", "ادامه تمرین با شکل"),
    ]
    spans = [
        {"pdf_page": 8, "printed_page": 8, "order": 0, "bbox": [0.1, 0.1, 0.9, 0.8], "bbox_provenance": "real"},
        {"pdf_page": 9, "printed_page": 9, "order": 0, "bbox": [0.1, 0.1, 0.9, 0.8], "bbox_provenance": "real"},
    ]
    parent = _make_unit(
        uid="p89", parent_id=None, book_id=book_id, grade="3", subject_id="math",
        kind="section", exercise_no=None, pdf_page=8, printed_page=8, seq=0,
        raw_text="تمرین\n۱ـ با توجه به شکل صفحه بعد پاسخ بده.", spans=spans, requires_visual=True,
    )
    child = _make_unit(
        uid="c89", parent_id="p89", book_id=book_id, grade="3", subject_id="math",
        kind="exercise", exercise_no="1", pdf_page=8, printed_page=8, seq=1,
        raw_text="۱ـ با توجه به شکل صفحه بعد پاسخ بده.", spans=spans,
        figure_ids=["fig-p9"], requires_visual=True,
    )
    figs = [{
        "figure_id": "fig-p9", "book_id": book_id, "pdf_page": 9, "printed_page": 9,
        "bbox": [0.2, 0.2, 0.7, 0.6], "unit_ids": ["c89"], "review_status": "auto",
    }]
    assets = tmp_path / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "fig-p9.png").write_bytes(base64.b64decode(_TINY_PNG_B64))
    books = [SimpleNamespace(book_id=book_id, pages=9)]
    qa = build_qa(books, pages, [parent, child], figs)
    root = tmp_path / "v2"
    target = root / "staging" / "multipage-fig"
    build_index(
        [parent, child], target, _FakeEmbedder(), figures=figs, pages=pages,
        catalog=[{"book_id": book_id, "pages": 9}], qa=qa,
        figure_assets_dir=assets, cache_dir=tmp_path / "cache",
    )
    rid = seal_build(target, root / "releases")
    rel = open_release(rid, root=root)
    scope = Scope(grade="3", book_id=book_id, subject_id="math", release_id=rid)

    res = search(rel, scope, "تمرین ۱ صفحه ۸", query_embedder=lambda _: [0.25] * 4)
    assert res.action == "answer", f"expected answer, got {res.action} ({res.reason})"
    fig_rows = [c for c in res.context if c.get("role") == "figure" and c.get("figure_id") == "fig-p9"]
    assert len(fig_rows) == 1
    assert fig_rows[0].get("image_path")
    assert Path(fig_rows[0]["image_path"]).is_file()


def test_tutor_attaches_figure_image_url_and_blocks_bbox_only(tmp_path):
    """PrimaryTutor must send cropped PNG image_url bytes when description is empty
    (never raw bbox text or leaked _image_path), and must refuse/not charge when
    a required figure has neither description nor readable PNG."""
    import base64
    from ai.primary.retrieve import SearchHit, SearchResult
    from backend.app.services.primary.tutor import PrimaryTutor

    book_id = "primary_1405_605"
    pages = [_page(book_id, p, None, "structural", "") for p in range(1, 10)] + [
        _page(book_id, 10, 2, "content", "فعالیت ۲ با توجه به الگوی زیر"),
    ]
    parent = _make_unit(
        uid="p10", parent_id=None, book_id=book_id, grade="6", subject_id="math",
        kind="section", section="فعالیت", exercise_no=None, pdf_page=10, printed_page=2, seq=0,
        raw_text="فعالیت\n۲ـ با توجه به الگوی زیر شکل پنجم را رسم کنید.", requires_visual=True,
    )
    child = _make_unit(
        uid="c10", parent_id="p10", book_id=book_id, grade="6", subject_id="math",
        kind="activity", section="فعالیت", exercise_no="2", pdf_page=10, printed_page=2, seq=1,
        raw_text="۲ـ با توجه به الگوی زیر شکل پنجم را رسم کنید.",
        figure_ids=["fig-pattern"], requires_visual=True,
    )
    figs = [{
        "figure_id": "fig-pattern", "book_id": book_id, "pdf_page": 10, "printed_page": 2,
        "bbox": [0.05, 0.565, 0.57, 0.66], "unit_ids": ["c10"], "review_status": "auto",
        "description": "",
    }]
    assets = tmp_path / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "fig-pattern.png").write_bytes(base64.b64decode(_TINY_PNG_B64))
    books = [SimpleNamespace(book_id=book_id, pages=10)]
    qa = build_qa(books, pages, [parent, child], figs)
    root = tmp_path / "v2"
    target = root / "staging" / "tutor-fig"
    build_index(
        [parent, child], target, _FakeEmbedder(), figures=figs, pages=pages,
        catalog=[{"book_id": book_id, "pages": 10}], qa=qa,
        figure_assets_dir=assets, cache_dir=tmp_path / "cache",
    )
    rid = seal_build(target, root / "releases")
    rel = open_release(rid, root=root)
    scope = Scope(grade="6", book_id=book_id, subject_id="math", release_id=rid)

    # Case A: usable PNG with empty description -> multimodal image_url, no bbox text, no _image_path leak
    captured = []

    def _capture_llm(messages):
        captured.append(messages)
        return "در این الگو تعداد دایره‌ها اضافه می‌شود [1] [3]."

    tutor = PrimaryTutor(rel, provider=_capture_llm, query_embedder=lambda _: [0.25] * 4)
    ans = tutor.answer(scope, {"text": "فعالیت ۲ صفحه ۲"})
    assert ans.grounding_status == "grounded"
    assert ans.billable is True
    assert ans.provider_calls == 1
    assert len(captured) == 1
    sys_msg = captured[0][0]["content"]
    assert "(کادر [" not in sys_msg
    user_content = captured[0][-1]["content"]
    assert isinstance(user_content, list)
    img_parts = [p for p in user_content if p.get("type") == "image_url"]
    assert len(img_parts) == 1
    assert img_parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
    for src in ans.evidence["sources"]:
        assert all(not k.startswith("_") for k in src.keys())

    # Case B: injected search context with missing PNG and empty description -> refused, 0 calls, not billable
    hit = SearchHit(
        unit_id="c10", score=1.0, kind="activity", section="فعالیت",
        exercise_no="2", part=None, printed_page=2, pdf_page=10,
        parent_id="p10", raw_text=child.raw_text, search_text=child.search_text,
        figure_ids=["fig-pattern"], requires_visual=True, sequence=1,
    )
    bad_result = SearchResult(
        action="answer", hits=[hit], reason="exact_match", query="فعالیت ۲ صفحه ۲", scope=scope,
        context=[
            {"role": "child", "unit_id": "c10", "parent_id": "p10", "book_id": book_id,
             "grade": "6", "subject_id": "math", "section": "فعالیت", "exercise_no": "2",
             "pdf_page": 10, "printed_page": 2, "raw_text": child.raw_text},
            {"role": "parent", "unit_id": "p10", "parent_id": None, "book_id": book_id,
             "grade": "6", "subject_id": "math", "section": "فعالیت", "exercise_no": None,
             "pdf_page": 10, "printed_page": 2, "raw_text": parent.raw_text},
            {"role": "figure", "figure_id": "fig-pattern", "book_id": book_id,
             "pdf_page": 10, "printed_page": 2, "bbox": [0.05, 0.565, 0.57, 0.66],
             "description": "", "image_path": str(tmp_path / "does-not-exist.png"),
             "review_status": "auto"},
        ],
    )
    calls_b = {"n": 0}

    def _forbidden_llm(messages):
        calls_b["n"] += 1
        return "پاسخ قطعی [1]."

    tutor_b = PrimaryTutor(
        release=None, provider=_forbidden_llm, search_fn=lambda s, q: bad_result,
    )
    ans_b = tutor_b.answer(scope, {"text": "فعالیت ۲ صفحه ۲"})
    assert ans_b.grounding_status == "insufficient"
    assert ans_b.answer_meta.get("missing_evidence") == "unusable_required_figure"
    assert ans_b.billable is False
    assert ans_b.provider_calls == 0
    assert ans_b.charged == 0
    assert calls_b["n"] == 0
    assert "عکس" in ans_b.text
    assert ans_b.next_actions == [{"type": "upload_image", "label": "ارسال عکس از صفحهٔ کتاب"}]


def test_tutor_missing_figure_from_retrieval_prompts_photo_upload(tmp_path):
    """When retrieval blocks with missing_required_figure, tutor returns the
    child-friendly photo-upload message and upload_image next_action with zero charge."""
    from ai.primary.retrieve import SearchResult
    from backend.app.services.primary.tutor import PrimaryTutor

    scope = Scope(grade="5", book_id="primary_1405_504", subject_id="writing", release_id="rel")
    res = SearchResult(
        action="insufficient", hits=[], reason="missing_required_figure",
        query="تمرین ۱ صفحه ۴۲", scope=scope, context=[],
    )
    calls = {"n": 0}

    def _forbidden_llm(messages):
        calls["n"] += 1
        return "پاسخ قطعی [1]."

    tutor = PrimaryTutor(release=None, provider=_forbidden_llm, search_fn=lambda s, q: res)
    ans = tutor.answer(scope, {"text": "تمرین ۱ صفحه ۴۲"})
    assert ans.grounding_status == "insufficient"
    assert ans.answer_meta.get("missing_evidence") == "missing_required_figure"
    assert ans.billable is False
    assert ans.provider_calls == 0
    assert ans.charged == 0
    assert calls["n"] == 0
    assert "عکس" in ans.text
    assert ans.next_actions == [{"type": "upload_image", "label": "ارسال عکس از صفحهٔ کتاب"}]


def test_tutor_sends_both_description_and_image_url_when_available(tmp_path):
    """When a linked figure has BOTH a Persian description and a readable PNG,
    PrimaryTutor._messages() must include BOTH the description text in system
    sources AND the base64 PNG image_url in the user message."""
    import base64
    from ai.primary.retrieve import SearchHit, SearchResult
    from backend.app.services.primary.tutor import PrimaryTutor

    book_id = "primary_1405_605"
    png_path = tmp_path / "fig-both.png"
    png_path.write_bytes(base64.b64decode(_TINY_PNG_B64))
    desc = "در شکل (۴) هفت مربع قرمز در دو ردیف دیده می‌شود: ۳ مربع بالا و ۴ مربع پایین."
    scope = Scope(grade="6", book_id=book_id, subject_id="math", release_id="rel")
    hit = SearchHit(
        unit_id="c10", score=1.0, kind="activity", section="فعالیت",
        exercise_no="2", part=None, printed_page=2, pdf_page=10,
        parent_id="p10", raw_text="۲ـ با توجه به الگوی زیر شکل پنجم را رسم کنید.",
        search_text="فعالیت ۲ الگوی مربع قرمز",
        figure_ids=["fig-both"], requires_visual=True, sequence=1,
    )
    res = SearchResult(
        action="answer", hits=[hit], reason="exact_match",
        query="فعالیت ۲ صفحه ۲", scope=scope,
        context=[
            {"role": "child", "unit_id": "c10", "parent_id": "p10", "book_id": book_id,
             "grade": "6", "subject_id": "math", "section": "فعالیت", "exercise_no": "2",
             "pdf_page": 10, "printed_page": 2, "raw_text": hit.raw_text},
            {"role": "parent", "unit_id": "p10", "parent_id": None, "book_id": book_id,
             "grade": "6", "subject_id": "math", "section": "فعالیت", "exercise_no": None,
             "pdf_page": 10, "printed_page": 2, "raw_text": "فعالیت\n" + hit.raw_text},
            {"role": "figure", "figure_id": "fig-both", "book_id": book_id,
             "pdf_page": 10, "printed_page": 2, "bbox": [0.04, 0.575, 0.72, 0.653],
             "description": desc, "image_path": str(png_path), "review_status": "auto"},
        ],
    )
    captured = []

    def _capture_llm(messages):
        captured.append(messages)
        return "در شکل چهارم هفت مربع قرمز دیده می‌شود [1] [3]."

    tutor = PrimaryTutor(release=None, provider=_capture_llm, search_fn=lambda s, q: res)
    ans = tutor.answer(scope, {"text": "فعالیت ۲ صفحه ۲"})
    assert ans.grounding_status == "grounded"
    assert ans.billable is True
    assert len(captured) == 1
    sys_msg = captured[0][0]["content"]
    assert desc in sys_msg
    user_content = captured[0][-1]["content"]
    assert isinstance(user_content, list)
    img_parts = [p for p in user_content if p.get("type") == "image_url"]
    assert len(img_parts) == 1
    assert img_parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
    for src in ans.evidence["sources"]:
        assert all(not k.startswith("_") for k in src.keys())
