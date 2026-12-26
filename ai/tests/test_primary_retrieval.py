#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T07: scoped exact + hybrid retrieval contract and grade-ambiguity parsing."""
import hashlib
from pathlib import Path

import pytest

from ai.primary.query import parse_query
from ai.primary.scope import Scope
from ai.primary.units import Unit, compute_content_hash


class FakeEmbedder:
    def __init__(self, dimension=4, model="test-embed"):
        self.dimension = dimension
        self.model = model
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        out = []
        for text in texts:
            d = hashlib.sha256(text.encode("utf-8")).digest()
            out.append([(d[i] % 97) / 97.0 for i in range(self.dimension)])
        return out


def _unit(uid, *, book="primary_1405_405", grade="4", subject="math", parent=None,
          kind="exercise", section="تمرین", ex=None, raw="", page=48, printed=42,
          order=0, seq=0, requires_visual=False, figure_ids=None, lesson_id=None):
    span = {"pdf_page": page, "printed_page": printed, "order": order,
            "bbox": [0.1, 0.1 + 0.05 * order, 0.8, 0.13 + 0.05 * order]}
    text = raw or f"متن {uid}"
    fig_list = list(figure_ids or [])
    chash = compute_content_hash(
        raw_text=text, figure_ids=fig_list, parent_id=parent,
        kind=kind, exercise_no=ex, part=None, spans=[span],
    )
    return Unit(
        unit_id=uid, parent_id=parent, book_id=book, education_level="primary",
        academic_year="1405-1406", grade=grade, subject_id=subject,
        chapter_id="1", lesson_id=lesson_id, section=section, exercise_no=ex,
        part=None, kind=kind, sequence=seq, pdf_page=page, printed_page=printed,
        bbox=span["bbox"], spans=[span], figure_ids=fig_list,
        requires_visual=requires_visual, raw_text=text,
        search_text=f"{section} {text}", source_sha256="d" * 64,
        content_hash=chash,
        method="layout_rules", confidence=0.9, review_status="auto",
    )


def _make_release(tmp_path, units, figures=None, name="rel"):
    from ai.primary.index import build_index, seal_build
    from ai.primary.release import open_release

    target = tmp_path / "staging" / name
    from types import SimpleNamespace
    from ai.primary.quality import build_qa
    by_book = {}
    covered = {}
    for u in units:
        u.content_hash = compute_content_hash(
            raw_text=u.raw_text, figure_ids=u.figure_ids, parent_id=u.parent_id,
            kind=u.kind, exercise_no=u.exercise_no, part=u.part, spans=u.spans,
        )
        by_book[u.book_id] = max(by_book.get(u.book_id, 0), int(u.pdf_page))
        if u.kind != "section":
            covered.setdefault(u.book_id, set()).add(int(u.pdf_page))
    pages = [{"book_id": bid, "pdf_page": p, "printed_page": p if p in covered.get(bid, set()) else None,
              "status": "content" if p in covered.get(bid, set()) else "structural",
              "reasons": [], "method": "test", "blocks": [], "review_status": "auto"}
             for bid, n in sorted(by_book.items()) for p in range(1, n + 1)]
    books = [SimpleNamespace(book_id=bid, pages=n) for bid, n in sorted(by_book.items())]
    qa = build_qa(books, pages, units, figures or [])
    import base64
    assets = None
    if figures:
        assets = tmp_path / f"assets-{name}"
        assets.mkdir(parents=True, exist_ok=True)
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        for fig in figures:
            if fig.get("figure_id"):
                (assets / f"{fig['figure_id']}.png").write_bytes(png)
    report = build_index(units, target, FakeEmbedder(), figures=figures or [],
                         pages=pages,
                         catalog=[{"book_id": b.book_id, "pages": b.pages} for b in books],
                         qa=qa, cache_dir=tmp_path / "cache",
                         figure_assets_dir=assets)
    release_id = seal_build(target, releases_root=tmp_path / "releases")
    return open_release(release_id, root=tmp_path)


def _base_units(extra=None):
    culture_parent = _unit("parent-culture", kind="section", section="فرهنگ نوشتن",
                           raw="فرهنگ نوشتن\nعدد بالای کسر", seq=0, order=0)
    culture_q2 = _unit("culture-q2", parent="parent-culture", section="فرهنگ نوشتن",
                       ex="2", raw="2- عدد بالای کسر (صورت) چه چیزی را مشخص می‌کند؟",
                       seq=1, order=1, requires_visual=True)
    practice_parent = _unit("parent-practice", kind="section", section="تمرین",
                            raw="تمرین\nکدام شکل", seq=2, order=2)
    practice_q1 = _unit("practice-q1", parent="parent-practice", section="تمرین",
                        ex="1", raw="1- شکل‌های زیر را رنگ کنید.",
                        seq=3, order=3, requires_visual=True)
    practice_q2 = _unit("practice-q2", parent="parent-practice", section="تمرین",
                        ex="2", raw="2- کدام شکل از نصف کوچک‌تر است؟",
                        seq=4, order=4, requires_visual=True,
                        figure_ids=["fig-circles"])
    concept_parent = _unit("parent-concept", kind="section", section="مفهوم",
                           raw="کسر و نصف", page=47, printed=41, seq=5, order=0)
    concept = _unit("concept-kasr", parent="parent-concept", section="مفهوم",
                    kind="explanation",
                    raw="کسر یک دوم یعنی نصف. کسر از دو عدد صورت و مخرج ساخته می‌شود.",
                    page=47, printed=41, seq=6, order=1)
    units = [culture_parent, culture_q2, practice_parent, practice_q1, practice_q2,
             concept_parent, concept]
    if extra:
        units.extend(extra)
    return units


FIGURES = [{
    "figure_id": "fig-circles", "book_id": "primary_1405_405", "pdf_page": 48,
    "printed_page": 42, "bbox": [0.5, 0.5, 0.9, 0.7], "unit_ids": ["practice-q2"],
}]


@pytest.fixture()
def release(tmp_path):
    return _make_release(tmp_path, _base_units(), FIGURES)


def _g4(release):
    return Scope(grade="4", book_id="primary_1405_405", subject_id="math",
                 release_id=release.release_id)


def test_primary_retrieval_contract(tmp_path, release, monkeypatch):
    from ai.primary.retrieve import search

    g4 = _g4(release)
    r = search(release, g4, "تمرین ۲ صفحه ۴۲")
    assert r.action == "answer"
    assert r.hits[0].unit_id == "practice-q2"
    assert all(h.printed_page == 42 for h in r.hits)
    roles = [c["role"] for c in r.context]
    assert "child" in roles and "parent" in roles and "figure" in roles
    # shared parent appears once and figures belong to the hit
    parent_ids = [c["unit_id"] for c in r.context if c["role"] == "parent"]
    assert parent_ids == ["parent-practice"]
    assert any(c.get("figure_id") == "fig-circles" for c in r.context)

    amb = search(release, g4, "سؤال ۲ صفحه ۴۲")
    assert amb.action == "clarify"
    assert amb.hits == [] or all(h.unit_id in ("culture-q2", "practice-q2") for h in amb.hits)

    mismatch = search(release, g4, "ریاضی سوم دبستان")
    assert mismatch.action == "clarify"
    assert mismatch.reason == "grade_mismatch"

    # Dense and lexical channels must receive the same filter.
    from ai.rag.lexical import BM25Index
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda text: [0.1, 0.2, 0.3, 0.4])
    seen = {"dense": [], "lexical": []}
    original_dense = release.dense_search

    def spy_dense(subject_id, vector, k=20, where=None):
        seen["dense"].append(where)
        return original_dense(subject_id, vector, k=k, where=where)

    monkeypatch.setattr(release, "dense_search", spy_dense)
    original_lexical = BM25Index.search

    def spy_lexical(self, query, k=50, where=None):
        seen["lexical"].append(where)
        return original_lexical(self, query, k=k, where=where)

    monkeypatch.setattr(BM25Index, "search", spy_lexical)
    topical = search(release, g4, "کسر چیست؟")
    assert topical.action == "answer" and topical.hits
    assert seen["dense"] and seen["lexical"]
    assert seen["dense"][0] == seen["lexical"][0]
    where = seen["dense"][0]
    assert where["book_id"] == "primary_1405_405"
    assert where["grade"] == "4"
    assert where["subject_id"] == "math"
    assert where["release_id"] == release.release_id


def test_digits_and_ordinals_normalize(release):
    from ai.primary.retrieve import search

    g4 = _g4(release)
    for query in ("تمرین ۲ صفحه ۴۲", "تمرین ٢ صفحه ٤٢", "تمرین 2 صفحه 42",
                  "تمرین دوم صفحه ۴۲"):
        r = search(release, g4, query)
        assert r.action == "answer", query
        assert r.hits[0].unit_id == "practice-q2", query


def test_grade_ambiguity_parsing_never_changes_grade_from_numbers(release):
    from ai.primary.retrieve import search

    assert parse_query("۳ هفتم").grade_mentioned is None
    assert parse_query("۳ هفتم").is_fraction is True
    assert parse_query("فصل ششم").grade_mentioned is None
    assert parse_query("فصل ششم").chapter_no == 6
    assert parse_query("سؤال چهارم").grade_mentioned is None
    assert parse_query("سؤال چهارم").exercise_no == "4"
    assert parse_query("سؤال ۴").grade_mentioned is None
    assert parse_query("پایه چهارم").grade_mentioned == "4"
    assert parse_query("کلاس پنجم").grade_mentioned == "5"
    assert parse_query("ریاضی ۳ دبستان").grade_mentioned == "3"
    assert parse_query("ریاضی سوم").grade_mentioned == "3"
    assert parse_query("فارسی سوم").grade_mentioned == "3"
    assert parse_query("نگارش پایه ۳").grade_mentioned == "3"
    assert parse_query("ریاضی ۳").grade_mentioned == "3"

    g4 = _g4(release)
    for query in ("۳ هفتم چیست؟", "فصل ششم را توضیح بده", "سؤال ۴ را حل کن"):
        result = search(release, g4, query)
        assert result.reason != "grade_mismatch", query
        assert all(h.printed_page in (41, 42) for h in result.hits)


def test_short_and_40_char_question_are_not_dropped(tmp_path):
    from ai.primary.retrieve import search

    short = _unit("short-q", kind="question", section="ایستگاه فکر",
                  raw="قطره چیست؟ آب در بطری بالایی میعان می‌کند.",
                  page=49, printed=43, seq=8, order=0)
    parent = _unit("parent-think", kind="section", section="ایستگاه فکر",
                   raw="ایستگاه فکر\nقطره چیست؟", page=49, printed=43, seq=7, order=0)
    short.parent_id = "parent-think"
    rel = _make_release(tmp_path, _base_units([parent, short]), FIGURES, name="short")
    g4 = Scope("4", "primary_1405_405", "math", rel.release_id)
    # dense unavailable -> lexical must serve short queries
    import ai.primary.retrieve as retrieve
    original = retrieve.embed_query
    retrieve.embed_query = lambda text: (_ for _ in ()).throw(RuntimeError("no dense"))
    try:
        r = search(rel, g4, "قطره چیست؟")
        assert r.action == "answer"
        assert any(h.unit_id == "short-q" for h in r.hits)
        r2 = search(rel, g4, "چرا در بطری بالایی قطره تشکیل شد؟")
        assert r2.action in ("answer", "insufficient")
    finally:
        retrieve.embed_query = original


def test_exact_miss_does_not_substitute_topical_and_no_result(tmp_path):
    from ai.primary.retrieve import search

    rel = _make_release(tmp_path, _base_units(), FIGURES, name="miss")
    g4 = Scope("4", "primary_1405_405", "math", rel.release_id)
    r = search(rel, g4, "تمرین ۹۹ صفحه ۴۲")
    assert r.action == "insufficient" and r.reason == "exact_not_found"
    assert r.hits == []

    import ai.primary.retrieve as retrieve
    original = retrieve.embed_query
    retrieve.embed_query = lambda text: (_ for _ in ()).throw(RuntimeError("no dense"))
    try:
        none = search(rel, g4, "واژه‌ای‌که‌هیچ‌جا‌نیست xyzzy")
        assert none.action == "insufficient" and none.hits == []
    finally:
        retrieve.embed_query = original


def test_new_release_same_size_uses_fresh_bm25_cache(tmp_path):
    from ai.primary.retrieve import search, _BM25_CACHE

    units_a = _base_units()
    for u in units_a:
        if u.kind != "section":
            u.raw_text = u.raw_text.replace("کسر", "متن‌قدیمی")
            u.search_text = f"{u.section} {u.raw_text}"
    units_b = _base_units()
    for u in units_b:
        if u.kind != "section":
            u.raw_text = u.raw_text.replace("کسر", "متن‌تازه")
            u.search_text = f"{u.section} {u.raw_text}"
    rel_a = _make_release(tmp_path, units_a, FIGURES, name="a")
    rel_b = _make_release(tmp_path, units_b, FIGURES, name="b")
    assert rel_a.release_id != rel_b.release_id
    assert len(list(rel_a.units())) == len(list(rel_b.units()))
    g4b = Scope("4", "primary_1405_405", "math", rel_b.release_id)

    import ai.primary.retrieve as retrieve
    original = retrieve.embed_query
    retrieve.embed_query = lambda text: (_ for _ in ()).throw(RuntimeError("no dense"))
    try:
        r = search(rel_b, g4b, "متن‌تازه")
        assert r.action == "answer"
        assert any("متن‌تازه" in h.raw_text for h in r.hits)
        assert all("متن‌قدیمی" not in h.raw_text for h in r.hits)
    finally:
        retrieve.embed_query = original


def test_cross_scope_candidates_are_dropped(tmp_path, release, monkeypatch):
    from ai.primary.retrieve import search
    from ai.rag.lexical import BM25Index

    g4 = _g4(release)
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda text: [0.5, 0.5, 0.5, 0.5])
    other = {
        "unit_id": "other-grade-unit", "book_id": "primary_1405_505",
        "grade": "5", "subject_id": "math", "release_id": release.release_id,
        "normalized_text": "کسر",
    }
    monkeypatch.setattr(release, "dense_search",
                        lambda subject_id, vector, k=20, where=None: [
                            {"payload": other, "score": None, "distance": 0.1}])
    monkeypatch.setattr(BM25Index, "search",
                        lambda self, query, k=50, where=None: [])
    r = search(release, g4, "کسر چیست؟")
    assert r.action == "insufficient"
    assert r.hits == []

    # same grade/release but wrong book is also dropped
    wrong_book = dict(other, unit_id="wrong-book", book_id="primary_1405_407", grade="4")
    monkeypatch.setattr(release, "dense_search",
                        lambda subject_id, vector, k=20, where=None: [
                            {"payload": wrong_book, "score": None, "distance": 0.1}])
    r2 = search(release, g4, "کسر چیست؟")
    assert r2.action == "insufficient" and r2.hits == []
