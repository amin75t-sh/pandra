#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Multi-book wiring tests: config registry, planner index, query normalizer terms,
strict vs concept-wide RAG retrieval, cross-book lesson grounding, insufficient
context, and the debug book-index endpoint. No network (embed/rerank are faked).
"""
import pytest
from fastapi.testclient import TestClient

import ai.config as C
import ai.rag.roadmap_planner as roadmap_planner
from ai.rag.roadmap_planner import book_index as planner_book_index
import ai.rag.query_normalizer as QN
import backend.app.services.roadmap_rag_context_service as rag_mod
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.schemas.roadmaps import LessonOutput, LessonSource
from backend.app.validation import validate_sources_against_rag_context
from backend.app.main import app

client = TestClient(app)
CHEM_IDS = {"shimi_10", "shimi_11", "shimi_12"}
MATH_IDS = {"riazi_10", "riazi_11", "riazi_12"}
FARSI_IDS = {"adabiat_11", "adabiat_12"}
CONFIGURED_IDS = CHEM_IDS | MATH_IDS | FARSI_IDS


# ===========================================================================
# A. Single-book backward compatibility
# ===========================================================================
def test_single_book_compat_wraps_book_meta(monkeypatch):
    monkeypatch.setattr(C, "BOOKS_META", [])          # simulate single-book setup
    books = C.get_books_meta()
    assert len(books) == 1
    assert books[0]["book"] == C.BOOK_META["book"]
    # planner index still exposes the old top-level keys
    idx = planner_book_index()
    assert idx["book"] == C.BOOK_META["book"]
    assert idx["grade"] == C.BOOK_META["grade"]
    assert idx["subject"] == C.BOOK_META["subject"]
    assert len(idx["books"]) == 1


# ===========================================================================
# B. Multi-book config
# ===========================================================================
def test_get_books_meta_returns_all_books():
    ids = {b["book_id"] for b in C.get_books_meta()}
    assert ids == CONFIGURED_IDS

def test_get_book_meta_lookup_variants():
    assert C.get_book_meta(book_id="shimi_11")["grade"] == "11"
    assert C.get_book_meta(book="شیمی ۳")["book_id"] == "shimi_12"
    assert C.get_book_meta(grade="10")["book_id"] == "shimi_10"
    # default falls back to the primary configured book
    assert C.get_book_meta()["book_id"] == C.BOOK_META["book_id"]

def test_get_book_index_includes_all_books():
    idx = C.get_book_index()
    seen = {e["book_id"] for e in idx}
    assert CONFIGURED_IDS.issubset(seen)


# ===========================================================================
# C. Planner input — no fabricated books/grades/chapters
# ===========================================================================
def test_planner_index_has_no_fake_books_or_grades():
    idx = planner_book_index(selected_book="شیمی ۳", selected_grade="12",
                             user_request="استوکیومتری")
    valid_grades = {b["grade"] for b in C.get_books_meta()}
    valid_books = {b["book"] for b in C.get_books_meta()}
    for e in idx["index"]:
        assert e["book_id"] in CONFIGURED_IDS
        assert e["book"] in valid_books
        assert str(e["grade"]) in valid_grades
    # focus book is ranked first
    assert idx["index"][0]["book"] == "شیمی ۳"


def test_planner_index_accepts_book_id_and_display_name():
    assert planner_book_index(selected_book="riazi_12")["book"] == "ریاضی ۳"
    assert planner_book_index(selected_book="ریاضی ۳")["book"] == "ریاضی ۳"


def test_planner_payload_canonicalizes_selected_book():
    payload = roadmap_planner._planner_payload("مشتق", "student", "riazi_12", None)
    assert payload["selected_book"] == "ریاضی ۳"

def test_planner_index_pages_only_real_or_null():
    """A book with neither indexed chunks nor a configured (TOC-derived) chapter
    map must not carry invented page ranges. Books that DO have a real TOC may
    expose those pages even if their PDF isn't indexed (e.g. image-only scans)."""
    books_with_chapters = {b["book"] for b in C.get_books_meta() if b.get("chapters")}
    idx = C.get_book_index()
    for e in idx:
        if not e["indexed"] and e["book"] not in books_with_chapters:
            assert e["page_start"] is None and e["page_end"] is None
            assert e["keywords"] == []


# ===========================================================================
# D. Query normalizer — receives glossary terms from config, no invention
# ===========================================================================
def test_query_normalizer_feeds_glossary_terms(monkeypatch):
    captured = {}
    def fake_chat(messages, max_tokens=500, temperature=0.0):
        captured["user"] = messages[-1]["content"]
        return '{"retrieval_queries": ["اسید"], "confidence": 0.9}'
    monkeypatch.setattr(QN, "chat", fake_chat)
    terms = C.get_glossary_terms()
    assert terms, "expected a non-empty glossary"
    out = QN.normalize_query("اسید چیست")
    # the real glossary terms were handed to the model
    assert terms[0] in captured["user"]
    # deterministic merge always includes the basics, deduped, nothing invented
    assert out["retrieval_queries"][0]  # non-empty
    assert "اسید چیست" in out["retrieval_queries"]
    assert len(out["retrieval_queries"]) == len(set(out["retrieval_queries"]))


# ===========================================================================
# E. RAG retrieval — strict vs concept-wide
# ===========================================================================
def _flatten_where(where):
    if not where:
        return {}
    out = {}
    for c in where.get("$and", [where]):
        if "$or" in c:
            # chapter is matched by number OR title; the fake chunks use the
            # number, so collapse the OR-clause to a single `chapter` condition.
            vals = {}
            for sub in c["$or"]:
                vals.update(sub)
            out["chapter"] = vals.get("chapter", next(iter(vals.values()), None))
        else:
            out.update(c)
    return out

class FakeStore:
    def __init__(self, chunks):
        self.chunks = chunks
        self.wheres = []
    def query(self, vector, k=20, where=None):
        self.wheres.append(_flatten_where(where))
        conds = _flatten_where(where)
        out = []
        for ch in self.chunks:
            if all(str(ch.get(f)) == str(v) for f, v in conds.items()):
                out.append({"payload": {**ch, "normalized_text": ch["text"],
                                        "id": ch["id"]}, "score": 0.8})
        return out[:k]

def _make_chunk(cid, book, grade, chapter, text, subject="شیمی"):
    return {"id": cid, "book": book, "grade": grade, "subject": subject,
            "chapter": chapter, "lesson": "", "section_title": text[:10],
            "page_start": 1, "page_end": 1, "type": "concept", "text": text}


def _enable_test_reranker(monkeypatch):
    monkeypatch.setattr(rag_mod.settings, "ROADMAP_ENABLE_RERANKER", True)
    monkeypatch.setattr(rag_mod, "reranker_available", lambda: True)

@pytest.fixture
def fake_embed_rerank(monkeypatch):
    _enable_test_reranker(monkeypatch)
    monkeypatch.setattr(rag_mod, "embed_texts", lambda texts, batch=32: [[0.0]] * len(texts))
    # default: high score so no broadening; score irrelevant of content
    def rk(query, docs):
        return [{"index": i, "score": 0.9 - i * 0.01} for i in range(len(docs))]
    monkeypatch.setattr(rag_mod, "rerank", rk)
    return monkeypatch

def test_strict_mode_filters_to_one_book(fake_embed_rerank):
    chunks = [_make_chunk("a1", "شیمی ۳", "12", "1", "محتوای کتاب دوازدهم"),
              _make_chunk("b1", "شیمی ۱", "10", "1", "محتوای کتاب دهم")]
    store = FakeStore(chunks)
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "اسید", "retrieval_queries": ["اسید"],
                       "filters": {"subject": "شیمی", "book": "شیمی ۳",
                                   "grade": "12", "chapter": "1"}})
    assert rc["filters_used"]["_mode"] == "strict"
    books = {c["book"] for c in rc["chunks"]}
    assert books == {"شیمی ۳"}                       # only the pinned book
    # the strict where carried book+grade+chapter+subject
    first_where = store.wheres[0]
    assert first_where.get("book") == "شیمی ۳"
    assert first_where.get("grade") == "12"
    assert first_where.get("chapter") == "1"

def test_concept_wide_mode_searches_across_books(fake_embed_rerank):
    chunks = [_make_chunk("a1", "شیمی ۳", "12", "1", "استوکیومتری دوازدهم"),
              _make_chunk("b1", "شیمی ۱", "10", "1", "مول و جرم مولی دهم")]
    store = FakeStore(chunks)
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "استوکیومتری",
                       "retrieval_queries": ["استوکیومتری"],
                       "filters": {"subject": "شیمی", "book": None,
                                   "grade": None, "chapter": None}})
    assert rc["filters_used"]["_mode"] == "concept_wide"
    books = {c["book"] for c in rc["chunks"]}
    assert books == {"شیمی ۳", "شیمی ۱"}             # cross-book
    # never mixes subjects: the where keeps subject
    assert store.wheres[0] == {"subject": "شیمی"}
    # every chunk carries book + grade metadata
    for c in rc["chunks"]:
        assert c["book"] and c["grade"]

def test_strict_weak_broadens_to_subject(monkeypatch):
    _enable_test_reranker(monkeypatch)
    monkeypatch.setattr(rag_mod, "embed_texts", lambda texts, batch=32: [[0.0]] * len(texts))
    # book ۳ weak (<0.5), book ۱ strong -> broadening should flip to concept_wide
    def rk(query, docs):
        return sorted(
            [{"index": i, "score": (0.9 if "PREREQ" in d else 0.4)}
             for i, d in enumerate(docs)],
            key=lambda r: r["score"], reverse=True)
    monkeypatch.setattr(rag_mod, "rerank", rk)
    chunks = [_make_chunk("a1", "شیمی ۳", "12", "1", "اسید کتاب فعلی"),
              _make_chunk("b1", "شیمی ۱", "10", "1", "اسید PREREQ پایه")]
    store = FakeStore(chunks)
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "اسید", "retrieval_queries": ["اسید"],
                       "filters": {"subject": "شیمی", "book": "شیمی ۳",
                                   "grade": "12", "chapter": "1"}})
    assert rc["filters_used"]["_mode"] == "concept_wide"
    assert rc["filters_used"].get("_filter_relaxed") is True
    assert {c["book"] for c in rc["chunks"]} == {"شیمی ۳", "شیمی ۱"}


def test_chapter_pin_matching_nothing_keeps_book_and_grade(fake_embed_rerank):
    """A book whose chunks carry no chapter metadata (chapter="unknown") makes a
    chapter pin match zero chunks. Retrieval must then drop only the chapter and
    stay on the pinned book+grade -- not jump to the whole subject.

    Regression for the wrong-grade grounding bug: دین و زندگی (۲) sessions came
    back with ~half their source pack from grade 10/12 books because the empty
    strict pass went straight to the subject-wide filter."""
    chunks = [_make_chunk("own1", "دین و زندگی (۲)", "11", "unknown", "هدایت الهی", subject="دین و زندگی"),
              _make_chunk("own2", "دین و زندگی (۲)", "11", "unknown", "تداوم هدایت", subject="دین و زندگی"),
              _make_chunk("own3", "دین و زندگی (۲)", "11", "unknown", "معجزه جاویدان", subject="دین و زندگی"),
              _make_chunk("g10", "دین و زندگی (۱)", "10", "unknown", "هدف زندگی", subject="دین و زندگی"),
              _make_chunk("g12", "دین و زندگی (۳)", "12", "unknown", "هستی بخش", subject="دین و زندگی")]
    store = FakeStore(chunks)
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "هدایت الهی", "retrieval_queries": ["هدایت الهی"],
                       "filters": {"subject": "دین و زندگی", "book": "دین و زندگی (۲)",
                                   "grade": "11", "chapter": "1"}})
    assert {c["grade"] for c in rc["chunks"]} == {"11"}          # no other grade leaked in
    assert rc["filters_used"].get("_chapter_dropped") is True    # traceable, not silent
    assert rc["filters_used"].get("_filter_relaxed") is not True


def test_pinned_chapter_trusted_despite_low_scores(monkeypatch):
    """An explicit book+chapter pin whose chunks exist must NOT be reported as
    insufficient just because a vague node query reranks them below threshold.

    Regression for the 'پیش‌نیاز: هندسه' bug: ریاضی ۳ chapter هندسه has real
    chunks, but the vague query 'مفهوم هندسه' scored them ~0.15 (< 0.30), so the
    node came back insufficient and refused to teach a chapter that is in the book.
    """
    _enable_test_reranker(monkeypatch)
    monkeypatch.setattr(rag_mod, "embed_texts", lambda texts, batch=32: [[0.0]] * len(texts))
    # every doc reranks low (below the 0.30 threshold): vague query vs specific content
    monkeypatch.setattr(rag_mod, "rerank",
                        lambda query, docs: [{"index": i, "score": 0.15 - i * 0.01}
                                             for i in range(len(docs))])
    # 3+ real chunks in the pinned book+chapter, plus an off-chapter chunk to prove
    # we do NOT broaden away from the explicit pin
    chunks = [_make_chunk("g1", "ریاضی ۳", "12", "6", "هندسه تحلیلی", subject="ریاضی"),
              _make_chunk("g2", "ریاضی ۳", "12", "6", "بردار در هندسه", subject="ریاضی"),
              _make_chunk("g3", "ریاضی ۳", "12", "6", "معادله خط", subject="ریاضی"),
              _make_chunk("o1", "ریاضی ۲", "11", "2", "هندسه پایه‌تر", subject="ریاضی")]
    store = FakeStore(chunks)
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "مفهوم هندسه در ریاضی ۳",
                       "retrieval_queries": ["هندسه در ریاضی ۳", "مفهوم هندسه پایه"],
                       "filters": {"subject": "ریاضی", "book": "ریاضی ۳",
                                   "grade": "12", "chapter": "6"}})
    assert rc["retrieval_status"] != "insufficient"          # trusted, teachable
    assert rc["filters_used"]["_mode"] == "strict_pinned"    # honored the pin
    assert rc["filters_used"].get("_filter_relaxed") is not True   # never broadened
    assert {c["book"] for c in rc["chunks"]} == {"ریاضی ۳"}  # stayed on pinned book
    assert len(rc["chunks"]) >= 3                            # kept a teaching set


def test_strict_tangential_passing_broadens_when_subject_clearly_better(monkeypatch):
    """The pinned book returns several chunks that PASS the threshold and top >= 0.5,
    but only tangentially touch the concept, while the real content lives in another
    grade's book. We must still broaden -- a score-only 'top < 0.5' gate can't.

    Regression for جرم مولی/جرم اتمی: a grade-11 شیمی۲ roadmap pinned شیمی۲, whose
    mole-adjacent chunks scored >= 0.5, so the grade-10 شیمی۱ content was never found.
    """
    _enable_test_reranker(monkeypatch)
    monkeypatch.setattr(rag_mod, "embed_texts", lambda texts, batch=32: [[0.0]] * len(texts))
    def rk(query, docs):
        # grade-10 REAL content reranks highest; grade-11 tangential chunks still
        # pass the 0.30 threshold with a healthy-looking top ~0.6.
        out = [{"index": i, "score": (0.92 if "REAL" in d else 0.6 - i * 0.01)}
               for i, d in enumerate(docs)]
        return sorted(out, key=lambda r: r["score"], reverse=True)
    monkeypatch.setattr(rag_mod, "rerank", rk)
    # book/grade pinned but NO chapter -> strict (not an explicit chapter pin)
    chunks = [_make_chunk("t1", "شیمی ۲", "11", "3", "مول در واکنش تانژانتی یک"),
              _make_chunk("t2", "شیمی ۲", "11", "3", "مول در واکنش تانژانتی دو"),
              _make_chunk("t3", "شیمی ۲", "11", "3", "مول در واکنش تانژانتی سه"),
              _make_chunk("r1", "شیمی ۱", "10", "1", "REAL جرم مولی و جرم اتمی")]
    store = FakeStore(chunks)
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "جرم مولی و جرم اتمی",
                       "retrieval_queries": ["جرم مولی", "جرم اتمی"],
                       "filters": {"subject": "شیمی", "book": "شیمی ۲", "grade": "11"}})
    assert rc["filters_used"]["_mode"] == "concept_wide"
    assert rc["filters_used"].get("_filter_relaxed") is True
    assert "شیمی ۱" in {c["book"] for c in rc["chunks"]}     # real content surfaced


def test_healthy_strict_pin_not_broadened_on_near_tie(fake_embed_rerank):
    """A pinned book that covers the concept well must NOT leak into other books
    just because the subject-wide pass returns a near-tie (guards the margin)."""
    chunks = [_make_chunk("a1", "شیمی ۲", "11", "2", "محتوای دقیق کتاب فعلی"),
              _make_chunk("a2", "شیمی ۲", "11", "2", "محتوای دقیق دیگر کتاب فعلی"),
              _make_chunk("a3", "شیمی ۲", "11", "2", "محتوای دقیق سوم کتاب فعلی"),
              _make_chunk("b1", "شیمی ۱", "10", "1", "محتوای پایه‌تر")]
    store = FakeStore(chunks)
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "اسید", "retrieval_queries": ["اسید"],
                       "filters": {"subject": "شیمی", "book": "شیمی ۲", "grade": "11"}})
    assert rc["filters_used"]["_mode"] == "strict"
    assert rc["filters_used"].get("_filter_relaxed") is not True
    assert {c["book"] for c in rc["chunks"]} == {"شیمی ۲"}


# ===========================================================================
# F. Lesson grounding — cross-book sources cite only retrieved chunks
# ===========================================================================
def test_cross_book_sources_must_be_retrieved():
    rag_context = {"chunks": [
        {"chunk_id": "a1", "book": "شیمی ۳", "grade": "12",
         "page_start": 13, "page_end": 13},
        {"chunk_id": "b1", "book": "شیمی ۱", "grade": "10",
         "page_start": 5, "page_end": 5}]}
    lesson = {"sources": [
        {"book": "شیمی ۳", "grade": "12", "chunk_id": "a1"},
        {"book": "شیمی ۱", "grade": "10", "chunk_id": "b1"}],
        "lesson_steps": []}
    validate_sources_against_rag_context(lesson, rag_context)   # both retrieved -> ok
    lesson["sources"].append({"book": "شیمی ۲", "grade": "11", "chunk_id": "ghost"})
    with pytest.raises(ValueError):
        validate_sources_against_rag_context(lesson, rag_context)

def test_lesson_source_schema_accepts_grade():
    s = LessonSource(book="شیمی ۱", grade="10", chunk_id="b1")
    assert s.grade == "10"


def test_lesson_uses_max_tokens_from_payload(monkeypatch):
    """Complete-coverage budget must flow through: payload['max_tokens'] -> chat().
    The backend injects settings.ROADMAP_LESSON_MAX_TOKENS into the payload."""
    import ai.rag.lesson_generator as LG
    from backend.app.config import settings
    assert isinstance(settings.ROADMAP_LESSON_MAX_TOKENS, int)
    assert settings.ROADMAP_LESSON_MAX_TOKENS > 3500      # bumped for full coverage

    captured = {}
    def fake_chat(messages, max_tokens=700, temperature=0.2):
        captured["max_tokens"] = max_tokens
        return ('{"type":"textbook_lesson_from_roadmap_item","roadmap_item_id":"n1",'
                '"lesson_steps":[],"context_status":"partial",'
                '"grounding_status":"partially_grounded"}')
    monkeypatch.setattr(LG, "chat", fake_chat)

    payload = {
        "roadmap_item": {"id": "n1", "header": "نسبت‌های مثلثاتی"},
        "rag_context": {"retrieval_status": "partial",
                        "chunks": [{"chunk_id": "c1", "text": "متن"}]},
        "max_tokens": 12345,
    }
    LG.generate_lesson(payload)
    assert captured["max_tokens"] == 12345                # payload value is honored


# ===========================================================================
# G. Insufficient context when multi-book metadata exists but no chunks indexed
# ===========================================================================
def test_missing_chunks_yields_insufficient(fake_embed_rerank):
    store = FakeStore([])                              # metadata exists, no chunks
    svc = RoadmapRagContextService(store=store)
    rc = svc.retrieve({"retrieval_query": "استوکیومتری",
                       "retrieval_queries": ["استوکیومتری"],
                       "filters": {"subject": "شیمی", "book": "شیمی ۱", "grade": "10"}})
    assert rc["retrieval_status"] == "insufficient"
    assert rc["chunks"] == []


# ===========================================================================
# Chunk metadata / unique IDs across books (extraction layer)
# ===========================================================================
def test_build_record_stamps_book_metadata_and_unique_ids():
    import ai.ingest.pipeline as TB
    blk = TB.Block(column_id="main", reading_order=0, x0=1.0, y0=2.0, x1=3.0, y1=4.0)
    ids = {}
    for bid in ("shimi_10", "shimi_11", "shimi_12"):
        bm = C.get_book_meta(book_id=bid)
        rec = TB.build_record("نمونه متن شیمی", None, blk, page1=20, typ="main_text",
                              conf=0.9, needs_vision=False, reasons=[],
                              printed_offset=bm.get("printed_offset") or 0, seq=0,
                              book_meta=bm, chapters=bm.get("chapters"))
        assert rec["book_id"] == bid
        assert rec["book"] == bm["book"]
        assert rec["grade"] == bm["grade"]
        assert rec["id"].startswith(bm["chunk_id_prefix"] + "-")
        ids[bid] = rec["id"]
    # same text+page+block, but ids differ per book (source_file in the hash)
    assert len(set(ids.values())) == 3

def test_build_record_unknown_chapter_when_no_map():
    """Books without a verified chapter map must report 'unknown', not invent one.

    Both halves of the guard matter, so both are asserted here. The second one
    is what protects every book whose chapters came from ai/cli/extract_chapters:
    those carry real printed page ranges but an unverified printed_offset, so
    the pdf->printed mapping is unknown and no chapter may be stamped from it."""
    import ai.ingest.pipeline as TB
    blk = TB.Block(column_id="main", reading_order=0, x0=1.0, y0=2.0, x1=3.0, y1=4.0)

    def record(book_meta, chapters, printed_offset):
        return TB.build_record("متن", None, blk, page1=50, typ="main_text", conf=0.9,
                               needs_vision=False, reasons=[],
                               printed_offset=printed_offset, seq=1,
                               book_meta=book_meta, chapters=chapters)

    bm = dict(C.get_book_meta(book_id="shimi_10"))
    # No chapter map at all. Built explicitly rather than by naming a book that
    # happens to have none today — chapters get extracted over time.
    no_chapters = record({**bm, "chapters": []}, [], 0)
    assert no_chapters["chapter"] == "unknown"
    assert no_chapters["page_start"] == 50            # real page preserved/retrievable

    # Chapters known, but where they sit in the PDF is not.
    unknown_offset = record(bm, bm.get("chapters"), None)
    assert unknown_offset["chapter"] == "unknown"


# ===========================================================================
# Debug endpoint
# ===========================================================================
def test_debug_book_index_endpoint():
    r = client.get("/api/roadmaps/debug/book-index")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["books_count"] == len(CONFIGURED_IDS)
    assert body["entries_count"] >= 3
    ids = {b["book_id"] for b in body["books"]}
    assert ids == CONFIGURED_IDS
    assert isinstance(body["sample_entries"], list)
