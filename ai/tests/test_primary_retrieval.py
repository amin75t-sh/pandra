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
          order=0, seq=0, requires_visual=False, figure_ids=None, lesson_id=None,
          chapter_id="1"):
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
        chapter_id=chapter_id, lesson_id=lesson_id, section=section, exercise_no=ex,
        part=None, kind=kind, sequence=seq, pdf_page=page, printed_page=printed,
        bbox=span["bbox"], spans=[span], figure_ids=fig_list,
        requires_visual=requires_visual, raw_text=text,
        search_text=f"{section} {text}", source_sha256="d" * 64,
        content_hash=chash,
        method="layout_rules", confidence=0.9, review_status="auto",
    )


def _make_release(tmp_path, units, figures=None, name="rel", embedder=None):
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
    report = build_index(units, target, embedder or FakeEmbedder(), figures=figures or [],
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
    clauses = where.get("$and")
    assert clauses, "Chroma needs a single top-level operator ($and)"
    flat = {}
    for clause in clauses:
        flat.update(clause)
    assert flat["book_id"] == "primary_1405_405"
    assert flat["grade"] == "4"
    assert flat["subject_id"] == "math"
    assert flat["release_id"] == release.release_id
    # Dense really ran (no silent dense_unavailable) and contributed hits.
    assert "dense_unavailable" not in (topical.reason or "")
    assert any(h.dense_rank is not None for h in topical.hits)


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


# ---- dense repair, bundle budget, outline and chapter/lesson filters -------

def _payload(unit, release, distance=0.1):
    return {
        "payload": {
            "unit_id": unit.unit_id, "book_id": unit.book_id,
            "grade": str(unit.grade), "subject_id": unit.subject_id,
            "release_id": release.release_id,
            "chapter_id": unit.chapter_id or "", "lesson_id": unit.lesson_id or "",
            "normalized_text": unit.search_text or unit.raw_text,
        },
        "distance": distance,
    }


def _install_dense(monkeypatch, release, ordered_units, seen=None, distances=None):
    from ai.rag.where import matches as where_matches

    def _fake_dense(subject_id, vector, k=20, where=None):
        if seen is not None:
            seen.append(where)
        out = []
        for idx, unit in enumerate(ordered_units):
            item = _payload(unit, release, (distances or {}).get(unit.unit_id, 0.1 + idx * 0.01))
            if where_matches(item["payload"], where):
                out.append(item)
        return out

    monkeypatch.setattr(release, "dense_search", _fake_dense)


class _SimEmbedder:
    """Similarity stand-in: texts about «فصل» and «زندگی با دیگران» are close."""
    model = "sim"
    dimension = 4

    def embed(self, texts):
        out = []
        for text in texts:
            t = str(text)
            if "فضل" in t or "فصل" in t or "زندگی با دیگران" in t:
                out.append([1.0, 0.0, 0.0, 0.0])
            else:
                out.append([0.0, 1.0, 0.0, 0.0])
        return out


def test_dense_finds_semantic_match_without_shared_words(tmp_path):
    from ai.primary.retrieve import search

    unit = _unit("life", kind="explanation", section="مفهوم", chapter_id="ch1",
                 raw="زندگی با دیگران نیاز به ارتباط دارد.", page=8, printed=2)
    rel = _make_release(tmp_path, [unit], name="sim", embedder=_SimEmbedder())
    g4 = Scope("4", "primary_1405_405", "math", rel.release_id)
    r = search(rel, g4, "فضل چیست؟",
               query_embedder=lambda t: _SimEmbedder().embed([t])[0])
    assert r.action == "answer"
    assert r.hits and r.hits[0].unit_id == "life"
    assert "dense_unavailable" not in (r.reason or "")
    assert any(h.dense_rank is not None for h in r.hits)
    # common typo «فضل اول» is normalised to «فصل اول» for structure parsing
    q = parse_query("فضل اول اجتماعی چیه؟")
    assert q.chapter_no == 1
    assert "فصل اول" in q.normalized


def _big_bundle_units(book="primary_1405_405", grade="4", subject="math"):
    units = []
    for i in range(1, 6):
        parent_id = f"p{i}"
        units.append(_unit(parent_id, kind="section", section=f"بخش {i}",
                           raw=(f"مقدمه بخش {i} " + "الف " * 1300), page=10 + i,
                           printed=10 + i, seq=0, order=0, chapter_id="1"))
        units.append(_unit(f"c{i}", parent=parent_id, kind="explanation",
                           section=f"بخش {i}",
                           raw=f"توضیح بخش {i} " + ("ب " * 60),
                           page=10 + i, printed=10 + i, seq=1, order=1, chapter_id="1"))
    return units


def test_bundle_budget_skips_overflowing_lower_hit_and_trims_hits(tmp_path, monkeypatch):
    from ai.primary.retrieve import search, CONTEXT_BUDGET
    from backend.app.services.primary.tutor import PrimaryTutor

    units = _big_bundle_units()
    rel = _make_release(tmp_path, units, name="budget")
    g4 = Scope("4", "primary_1405_405", "math", rel.release_id)
    children = [u for u in units if u.kind != "section"]
    assert 5 * (2200 + 200) > CONTEXT_BUDGET
    _install_dense(monkeypatch, rel, children)
    r = search(rel, g4, "zzzqqq", query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r.action == "answer", r.reason
    assert 0 < len(r.hits) < 5
    assert "context_truncated" not in (r.reason or "")
    context_ids = {c.get("unit_id") for c in r.context if c.get("role") == "child"}
    assert {h.unit_id for h in r.hits} == context_ids
    # the tutor answers from the kept top bundles instead of refusing
    captured = []

    def _provider(messages):
        captured.append(messages)
        return "پاسخ از منبع اول [1]."

    ans = PrimaryTutor(rel, provider=_provider,
                       query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4]).answer(
        g4, {"text": "zzzqqq", "query": "zzzqqq"})
    assert ans.grounding_status == "grounded", ans.answer_meta
    assert ans.provider_calls == 1
    assert captured and "[1]" in captured[0][0]["content"]


def test_lower_hit_missing_figure_is_skipped_not_fatal(tmp_path, monkeypatch):
    from ai.primary.retrieve import search
    from backend.app.services.primary.tutor import PrimaryTutor

    units = []
    for i in range(1, 4):
        units.append(_unit(f"ok{i}", kind="explanation", section="بخش",
                           raw=f"متن سالم {i}", page=20 + i, printed=14 + i, seq=i))
    units.append(_unit("bad-fig", kind="activity", section="فعالیت",
                       raw="فعالیت با شکل", page=30, printed=24, seq=9,
                       requires_visual=True, figure_ids=[]))
    rel = _make_release(tmp_path, units, name="lowfig")
    g4 = Scope("4", "primary_1405_405", "math", rel.release_id)
    _install_dense(monkeypatch, rel, [units[0], units[1], units[2], units[3]])
    r = search(rel, g4, "zzzqqq", query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r.action == "answer"
    assert all(h.unit_id != "bad-fig" for h in r.hits)
    ans = PrimaryTutor(rel, provider=lambda m: "جواب [1].",
                       query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4]).answer(
        g4, {"text": "zzzqqq", "query": "zzzqqq"})
    assert ans.grounding_status == "grounded"


def test_first_hit_over_budget_is_still_insufficient(tmp_path, monkeypatch):
    from ai.primary.retrieve import search

    units = [
        _unit("huge-parent", kind="section", section="بخش",
              raw="پدر " + ("پ " * 6000), page=40, printed=34, seq=0),
        _unit("huge-child", parent="huge-parent", kind="explanation", section="بخش",
              raw="فرزند " + ("ف " * 6000), page=40, printed=34, seq=1),
    ]
    rel = _make_release(tmp_path, units, name="huge")
    g4 = Scope("4", "primary_1405_405", "math", rel.release_id)
    _install_dense(monkeypatch, rel, [units[1]])
    r = search(rel, g4, "zzzqqq", query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r.action == "insufficient"
    assert r.reason == "context_budget_exceeded"


def test_parent_lesson_boundary_is_not_fatal(tmp_path, monkeypatch):
    from ai.primary.retrieve import search

    units = [
        _unit("parent-boundary", kind="section", section="فعالیت",
              raw="صورت فعالیت", page=50, printed=44, seq=0, lesson_id="ls2"),
        _unit("child-boundary", parent="parent-boundary", kind="activity",
              section="فعالیت", raw="در مرز دو درس", page=50, printed=44,
              seq=1, lesson_id="ls1"),
    ]
    rel = _make_release(tmp_path, units, name="boundary")
    g4 = Scope("4", "primary_1405_405", "math", rel.release_id)
    _install_dense(monkeypatch, rel, [units[1]])
    r = search(rel, g4, "zzzqqq", query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r.action == "answer"
    assert "context_truncated" not in (r.reason or "")
    assert any(c.get("role") == "parent" and c.get("unit_id") == "parent-boundary"
               for c in r.context)


def _social_units():
    book, grade, subject = "primary_1405_507", "5", "social_studies"
    return [
        _unit("s-ch1-ls1", book=book, grade=grade, subject=subject,
              kind="explanation", section="خوب گوش کنیم",
              raw="من با دیگران ارتباط برقرار می‌کنم و خوب گوش می‌کنم.",
              page=8, printed=2, seq=0, chapter_id="ch1", lesson_id="ls1"),
        _unit("s-ch2-ls5", book=book, grade=grade, subject=subject,
              kind="explanation", section="جمعیت",
              raw="جمعیت ایران در شهرها و روستاها زندگی می‌کنند.",
              page=30, printed=24, seq=1, chapter_id="ch2", lesson_id="ls5"),
    ]


def test_outline_lists_chapters_with_real_titles_and_printed_pages(tmp_path, monkeypatch):
    from ai.primary.retrieve import search
    from backend.app.services.primary.tutor import PrimaryTutor

    units = _social_units()
    rel = _make_release(tmp_path, units, name="outline")
    scope = Scope("5", "primary_1405_507", "social_studies", rel.release_id)
    r = search(rel, scope, "فصل‌هایی که داری رو بهم بده")
    assert r.action == "answer" and r.reason == "outline"
    assert len(r.context) == 5
    joined = "\n".join(c["raw_text"] for c in r.context)
    assert "زندگی با دیگران" in joined and "سرزمین ما" in joined
    assert "صفحه‌های 1 تا 22" in joined          # فصل ۱: pdf 7..28 → printed 1..22
    assert "کشورهای همسایه (۲)" in joined
    assert "درس ۱۲: حرکت‌های زمین" in joined  # real lesson 12 (map id ls13)
    captured = []

    def _provider(messages):
        captured.append(messages)
        return "این کتاب پنج فصل دارد [1]."

    ans = PrimaryTutor(rel, provider=_provider).answer(
        scope, {"text": "فصل‌هایی که داری رو بهم بده"})
    assert ans.grounding_status == "grounded"
    assert ans.evidence["sources"] and "زندگی با دیگران" in captured[0][0]["content"]


def test_chapter_and_lesson_queries_filter_and_prepend_outline(tmp_path, monkeypatch):
    from ai.primary.retrieve import search
    from ai.rag.where import matches as where_matches

    units = _social_units()
    rel = _make_release(tmp_path, units, name="chapter")
    scope = Scope("5", "primary_1405_507", "social_studies", rel.release_id)
    seen = []
    _install_dense(monkeypatch, rel, [units[1], units[0]], seen=seen)

    r = search(rel, scope, "فصل اول اجتماعی چیه؟",
               query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r.action == "answer"
    assert r.hits and all(h.unit_id == "s-ch1-ls1" for h in r.hits)
    assert any({"chapter_id": "ch1"} in (w.get("$and") or []) for w in seen)
    assert r.context[0]["kind"] == "outline"
    assert "زندگی با دیگران" in r.context[0]["raw_text"]
    assert "درس ۱:" in r.context[0]["raw_text"]

    seen.clear()
    r2 = search(rel, scope, "درس اول چه می‌گوید؟",
                query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r2.action == "answer"
    assert r2.hits and all(h.unit_id == "s-ch1-ls1" for h in r2.hits)
    assert any({"lesson_id": "ls1"} in (w.get("$and") or []) for w in seen)
    assert r2.context[0]["kind"] == "outline"
    assert "درس ۱: من با دیگران ارتباط برقرار می‌کنم" in r2.context[0]["raw_text"]
    from ai.primary.outline import lesson_id_for_number, outline_for_book
    book_outline = outline_for_book(rel, "primary_1405_507")
    assert lesson_id_for_number(book_outline, 12) == "ls13"  # unnumbered split ls12


def test_outline_uses_lessons_when_book_has_no_chapters(tmp_path):
    from ai.primary.retrieve import search

    unit = _unit("sci-ls1", book="primary_1405_506", grade="5", subject="science",
                 kind="explanation", section="زنگ علوم", raw="متن درس علوم",
                 page=9, printed=3, seq=0, chapter_id=None, lesson_id="ls1")
    rel = _make_release(tmp_path, [unit], name="lessons-only")
    scope = Scope("5", "primary_1405_506", "science", rel.release_id)
    r = search(rel, scope, "درس‌های کتاب را به من بگو")
    assert r.action == "answer" and r.reason == "outline"
    joined = "\n".join(c["raw_text"] for c in r.context)
    assert "درس ۱: زنگ علوم" in joined
    assert all(c["kind"] == "outline" for c in r.context)


def test_outline_detection_avoids_false_positives_and_slices_chapter_lesson(tmp_path):
    from ai.primary.retrieve import search

    # Positive outline queries
    for q in (
        "فصل‌هایی که داری رو بهم بده",
        "فصل های که داری رو بهم بده",
        "درس‌های کتاب را به من بگو",
        "اسم کل درس‌ها و فصل‌های کتاب اجتماعی بگو",
        "درس‌های فصل اول چیه؟",
        "اسم درس اول چیه؟",
    ):
        assert parse_query(q).is_outline is True, q

    # Negative queries: seasons, exact page lookups, materials list, broad single-chapter asks
    for q in (
        "فصل‌های سال چطور به وجود می‌آیند؟",
        "تغییر فصل‌ها به چه علتی است؟",
        "تمرین‌های درس‌های صفحه ۴۲",
        "فهرست مواد آزمایش صفحه ۱۵",
        "فصل اول اجتماعی چیه؟",
        "من از فضل اول امتحان دارم بهم درسش بده",
    ):
        assert parse_query(q).is_outline is False, q

    # Exact lookup beats outline even if outline-like words appear
    units = _social_units()
    exact_u = _unit("ex-42", book="primary_1405_507", grade="5", subject="social_studies",
                    kind="exercise", section="تمرین", ex="1",
                    raw="تمرین ۱ درباره درس‌های قبلی", page=48, printed=42, seq=10,
                    chapter_id="ch2", lesson_id="ls7")
    rel = _make_release(tmp_path, units + [exact_u], name="outline-slice")
    scope = Scope("5", "primary_1405_507", "social_studies", rel.release_id)
    r_exact = search(rel, scope, "تمرین‌های درس‌های صفحه ۴۲")
    assert r_exact.action == "answer" and r_exact.reason != "outline"
    assert any(h.unit_id == "ex-42" for h in r_exact.hits)

    # Outline sliced by chapter / lesson
    r_ch1 = search(rel, scope, "درس‌های فصل اول چیه؟")
    assert r_ch1.action == "answer" and r_ch1.reason == "outline"
    assert len(r_ch1.context) == 1
    assert "زندگی با دیگران" in r_ch1.context[0]["raw_text"]
    assert "سرزمین ما" not in r_ch1.context[0]["raw_text"]

    r_ls1 = search(rel, scope, "اسم درس اول چیه؟")
    assert r_ls1.action == "answer" and r_ls1.reason == "outline"
    assert len(r_ls1.context) == 1
    assert "درس ۱: من با دیگران ارتباط برقرار می‌کنم" in r_ls1.context[0]["raw_text"]
    assert "درس ۲:" not in r_ls1.context[0]["raw_text"]


def test_broad_chapter_query_falls_back_and_orders_from_start(tmp_path, monkeypatch):
    from ai.primary.retrieve import search
    from ai.rag.lexical import BM25Index

    book, grade, subject = "primary_1405_507", "5", "social_studies"
    ch1_start = _unit("s-ch1-start", book=book, grade=grade, subject=subject,
                      kind="explanation", section="شروع درس اول",
                      raw="ارتباط با دیگران و خوب گوش دادن.",
                      page=8, printed=2, seq=0, chapter_id="ch1", lesson_id="ls1")
    ch1_later = _unit("s-ch1-later", book=book, grade=grade, subject=subject,
                      kind="activity", section="فعالیت انتهای فصل",
                      raw="فعالیت پایانی درباره گروه‌های اجتماعی.",
                      page=25, printed=19, seq=5, chapter_id="ch1", lesson_id="ls4")
    ch2_u = _unit("s-ch2-ls5", book=book, grade=grade, subject=subject,
                  kind="explanation", section="جمعیت",
                  raw="جمعیت ایران در شهرها و روستاها زندگی می‌کنند.",
                  page=30, printed=24, seq=10, chapter_id="ch2", lesson_id="ls5")
    rel = _make_release(tmp_path, [ch1_later, ch1_start, ch2_u], name="broad-ch1")
    scope = Scope(grade, book, subject, rel.release_id)

    # 1) Dense fails and BM25 returns nothing -> must fall back to start of ch1, never ch2
    def _boom(*a, **kw):
        raise RuntimeError("dense down")

    monkeypatch.setattr("ai.primary.retrieve.embed_query", _boom)
    monkeypatch.setattr(BM25Index, "search", lambda self, query, k=50, where=None: [])
    r_fb = search(rel, scope, "من از فضل اول امتحان دارم بهم درسش بده")
    assert r_fb.action == "answer"
    assert "structure_fallback" in (r_fb.reason or "")
    assert r_fb.hits and r_fb.hits[0].unit_id == "s-ch1-start"
    assert all(h.unit_id != "s-ch2-ls5" for h in r_fb.hits)
    assert r_fb.context[0]["kind"] == "outline"
    assert "زندگی با دیگران" in r_fb.context[0]["raw_text"]

    # 2) Hybrid hits ch1_later first -> broad query must still start from ch1_start
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda t: [0.1, 0.2, 0.3, 0.4])
    _install_dense(monkeypatch, rel, [ch1_later, ch1_start, ch2_u])
    r_ord = search(rel, scope, "فصل اول را درس بده",
                   query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r_ord.action == "answer"
    assert r_ord.hits and r_ord.hits[0].unit_id == "s-ch1-start"
    assert all(h.unit_id != "s-ch2-ls5" for h in r_ord.hits)
    assert r_ord.context[0]["kind"] == "outline"


def test_outline_prefix_respects_context_and_prompt_budgets(tmp_path, monkeypatch):
    from ai.primary.retrieve import CONTEXT_BUDGET, PROMPT_SOURCE_BUDGET, search
    from backend.app.services.primary.tutor import PrimaryTutor

    book, grade, subject = "primary_1405_507", "5", "social_studies"
    units = []
    for i in range(4):
        raw = f"متن آموزشی بخش {i} " + ("درباره ارتباط و گفت‌وگو در مدرسه. " * 120)
        units.append(_unit(f"big-ch1-{i}", book=book, grade=grade, subject=subject,
                           kind="explanation", section="درس اول",
                           raw=raw, page=8 + i, printed=2 + i, seq=i,
                           chapter_id="ch1", lesson_id="ls1"))
    rel = _make_release(tmp_path, units, name="outline-budget")
    scope = Scope(grade, book, subject, rel.release_id)
    _install_dense(monkeypatch, rel, units)

    r = search(rel, scope, "فصل اول را درس بده",
               query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4])
    assert r.action == "answer"
    assert r.context[0]["kind"] == "outline"
    total_chars = sum(len(c.get("raw_text") or "") for c in r.context)
    assert total_chars <= CONTEXT_BUDGET
    assert total_chars <= PROMPT_SOURCE_BUDGET

    ans = PrimaryTutor(
        rel, provider=lambda msgs: "پاسخ بر اساس کتاب [1].",
        query_embedder=lambda t: [0.1, 0.2, 0.3, 0.4],
    ).answer(scope, {"text": "فصل اول را درس بده"})
    assert ans.grounding_status == "grounded"
    assert ans.answer_meta.get("missing_evidence") != "prompt_budget"
