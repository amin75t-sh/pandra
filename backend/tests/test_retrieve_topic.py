#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Topic-mode retrieval, chunk-quality gate, and the tutor's budget selection.

«مثلثات» is not a question, it is a chapter: answering it from the same 5 chunks
as a point question can never cover سینوس/کسینوس/رادیان — especially when the
student never types those words. retrieve_topic finds the chapter the best hits
agree on and runs a second, chapter-scoped pass over it.

The quality gate exists because the index holds table-of-contents pages and OCR
crumbs («a», «π5») that embed close to the topic word, teach nothing, and each
burn a top-K slot.
"""
import pytest

import ai.rag.retrieve as retrieve_mod
from ai.rag.retrieve import retrieve_multi, retrieve_topic
from backend.app.services.tutor_rag_service import TutorRagService

TEXT = "متن آموزشی " * 30          # comfortably above MIN_CHUNK_CHARS


class ChapterStore:
    """Fake store that honours a {'chapter': ...} / $and metadata filter."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.wheres = []

    @staticmethod
    def _matches(payload, where):
        if not where:
            return True
        if "$and" in where:
            return all(ChapterStore._matches(payload, w) for w in where["$and"])
        return all(str(payload.get(k)) == str(v) for k, v in where.items())

    def query(self, vector, k=20, where=None):
        self.wheres.append(where)
        out = [c for c in self.chunks if self._matches(c["payload"], where)]
        out.sort(key=lambda c: c["score"], reverse=True)
        return [dict(c) for c in out[:k]]

    def count(self):
        return len(self.chunks)


def _chunk(cid, score, chapter="4", grade="11", ctype="main_text", text=TEXT):
    return {"payload": {"id": cid, "subject": "ریاضی", "book": "ریاضی ۲",
                        "grade": grade, "chapter": chapter, "chapter_title": "مثلثات",
                        "page_start": 79, "type": ctype, "normalized_text": text},
            "score": score}


@pytest.fixture(autouse=True)
def _mock_providers(monkeypatch):
    monkeypatch.setattr(retrieve_mod, "embed_texts",
                        lambda texts, *a, **k: [[0.0] for _ in texts])
    monkeypatch.setattr(retrieve_mod, "rerank",
                        lambda query, docs: [{"index": i, "document": d,
                                              "score": 1.0 - i * 1e-6}
                                             for i, d in enumerate(docs)])
    yield


# ---- chunk-quality gate ----------------------------------------------------

def test_short_chunks_are_dropped_before_ranking():
    """The «a» / TOC-page problem: high similarity, no teaching content."""
    store = ChapterStore([_chunk("toc", 0.99, text="فصل ۴ مثلثات"),
                          _chunk("real", 0.50)])
    hits = retrieve_multi(["مثلثات"], store, rerank_query="مثلثات", k=5)
    assert [h["payload"]["id"] for h in hits] == ["real"]


def test_short_literature_chunks_survive_the_gate():
    """Persian poetry is short by nature — 138 of farsi_books' chunks sit under
    the length floor, so a blind gate would delete the subject's actual content."""
    store = ChapterStore([_chunk("beyt", 0.70, ctype="literature",
                                 text="بنی آدم اعضای یک پیکرند")])
    hits = retrieve_multi(["شعر سعدی"], store, rerank_query="شعر سعدی", k=5)
    assert [h["payload"]["id"] for h in hits] == ["beyt"]


def test_short_equations_survive_for_calculation_questions():
    store = ChapterStore([_chunk("eq", 0.70, ctype="equation",
                                 text="lim x→1 (x²−1)/(x−1) = 2")])
    assert retrieve_multi(["حد را حساب کن"], store, rerank_query="حد", k=5,
                          question_type="calculation")
    # ...but the same crumb is gated out of a conceptual answer
    assert retrieve_multi(["حد یعنی چه"], store, rerank_query="حد", k=5,
                          question_type="conceptual") == []


def test_formula_chunks_are_penalised_for_conceptual_questions():
    store = ChapterStore([_chunk("formula", 0.62, ctype="formula"),
                          _chunk("prose", 0.60)])
    hits = retrieve_multi(["مثلثات"], store, rerank_query="مثلثات", k=2,
                          question_type="conceptual")
    assert [h["payload"]["id"] for h in hits] == ["prose", "formula"]


def test_formula_chunks_are_kept_first_for_calculation_questions():
    store = ChapterStore([_chunk("formula", 0.62, ctype="formula"),
                          _chunk("prose", 0.60)])
    hits = retrieve_multi(["محاسبه"], store, rerank_query="محاسبه", k=2,
                          question_type="calculation")
    assert [h["payload"]["id"] for h in hits] == ["formula", "prose"]


# ---- topic mode ------------------------------------------------------------

def test_topic_mode_pulls_the_rest_of_the_named_chapter():
    """Chunks the student's words never match (سینوس/کسینوس) must still arrive,
    because they sit in the chapter whose title the student named."""
    chunks = [_chunk(f"trig{i}", 0.60 - i * 0.01) for i in range(3)]
    # low-similarity chapter siblings: unreachable by similarity alone at k=4
    chunks += [_chunk("sin", 0.20), _chunk("cos", 0.19)]
    # a stronger match from ANOTHER chapter, so the pool is not chapter-pure
    chunks += [_chunk("geo", 0.61, chapter="2")]
    store = ChapterStore(chunks)

    narrow = retrieve_multi(["مثلثات"], store, rerank_query="مثلثات",
                            n_dense=4, k=4)
    assert "sin" not in [h["payload"]["id"] for h in narrow]

    # topic mode also widens n_dense (tutor: 40 vs 20), so the chapter pass can
    # actually reach the chapter's quieter chunks
    wide = retrieve_topic(["مثلثات"], store, rerank_query="مثلثات",
                          n_dense=10, k=6)
    ids = [h["payload"]["id"] for h in wide]
    assert "sin" in ids and "cos" in ids


def test_topic_mode_scopes_the_second_pass_to_the_chapter():
    store = ChapterStore([_chunk(f"c{i}", 0.6 - i * 0.01) for i in range(4)])
    retrieve_topic(["مثلثات"], store, rerank_query="مثلثات", n_dense=10, k=5,
                   where={"subject": "ریاضی"})
    assert store.wheres[0] == {"subject": "ریاضی"}
    assert store.wheres[-1] == {"$and": [{"subject": "ریاضی"},
                                         {"grade": "11"}, {"chapter": "4"}]}


def test_no_chapter_expansion_when_hits_are_scattered():
    """A narrow question spread over many chapters must not drag in a whole one."""
    store = ChapterStore([_chunk(f"c{i}", 0.6 - i * 0.01, chapter=str(i))
                          for i in range(6)])
    retrieve_topic(["سؤال دقیق"], store, rerank_query="سؤال دقیق", n_dense=10, k=5,
                   where={"subject": "ریاضی"})
    assert store.wheres == [{"subject": "ریاضی"}]      # one pass only


# ---- tutor budget selection ------------------------------------------------

def test_tutor_uses_topic_budget_for_broad_learning(monkeypatch):
    seen = {}

    def fake_topic(queries, store, rerank_query, n_dense, k, where, question_type=None, **_kw):
        seen.update(mode="topic", k=k, n_dense=n_dense)
        return []

    monkeypatch.setattr("backend.app.services.tutor_rag_service.retrieve_topic",
                        fake_topic)
    svc = TutorRagService(store=ChapterStore([]))
    svc._retrieve("ریاضی", ["مثلثات"], "مثلثات",
                  {"question_type": "broad_learning", "answer_depth": "deep"})
    assert seen == {"mode": "topic", "k": svc.topic_top_k, "n_dense": svc.topic_n_dense}


@pytest.mark.parametrize("text, plan, expected", [
    # the original complaint: the router labels the bare word only `conceptual`,
    # but a bare chapter name is the most topic-shaped ask there is
    ("مثلثات", {"question_type": "conceptual", "answer_depth": "standard"}, True),
    ("اسید و باز", {"question_type": "conceptual"}, True),
    ("سینوس و کسینوس چیست؟", {"question_type": "conceptual"}, False),
    ("مشتق تابع را چگونه حساب کنیم؟", {"question_type": "conceptual"}, False),
    # a calculation stays narrow even when it is phrased as three bare words
    ("سینوس ۳۰ درجه", {"question_type": "calculation"}, False),
    # and the router's own broad label still wins regardless of phrasing
    ("همه چیز دربارهٔ مثلثات را برایم توضیح بده",
     {"question_type": "broad_learning"}, True),
])
def test_topic_ask_detection(text, plan, expected):
    assert TutorRagService(store=ChapterStore([]))._is_topic_ask(plan, text) is expected


def test_tutor_uses_point_budget_for_a_normal_question(monkeypatch):
    seen = {}

    def fake_multi(queries, store, rerank_query, n_dense, k, where,
                   question_type=None, collection=None, **_kw):
        seen.update(mode="multi", k=k, n_dense=n_dense)
        return []

    monkeypatch.setattr("backend.app.services.tutor_rag_service.retrieve_multi",
                        fake_multi)
    svc = TutorRagService(store=ChapterStore([]))
    svc._retrieve("ریاضی", ["سینوس ۳۰"], "سینوس ۳۰",
                  {"question_type": "calculation", "answer_depth": "standard"})
    assert seen == {"mode": "multi", "k": svc.top_k, "n_dense": svc.n_dense}
