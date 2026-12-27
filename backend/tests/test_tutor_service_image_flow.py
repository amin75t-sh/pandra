#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Image-to-teaching flow: deterministic reply routing, topic-based retrieval
queries, grade choice, next actions, and the dedicated image-teaching RAG
method (never withheld when the model omits a citation)."""
import pytest

from backend.app.services.tutor_service import (
    TutorService, _classify_pending_reading_reply, _retrieval_queries_for_reading)
from backend.app.services.tutor_rag_service import TutorRagService
import backend.app.services.tutor_rag_service as rag_mod
import ai.rag.retrieve as retrieve_mod


READING = {
    "kind": "problem",
    "reading": "برگهٔ آزمون با چند سؤال",
    "subject": "ریاضی",
    "grade_hint": "10",
    "topics": ["مشتق و قاعدهٔ زنجیره‌ای", "حد و پیوستگی"],
    "questions": [
        {"num": "۱", "summary": "مشتق تابع توان", "topic": "قاعدهٔ توان در مشتق"},
        {"num": "۲", "summary": "حد در بی‌نهایت", "topic": "حد در بی‌نهایت"},
        {"num": "۳", "summary": "پیوستگی تابع", "topic": "شرط پیوستگی"},
    ],
    "data": {},
    "verbatim": ["مشتق"],
    "query": "آزمون نهایی ریاضی خرداد ۱۴۰۴ پاسخ تشریحی مشتق",
    "unclear": [],
}


# ---- deterministic confirm vs correction classifier -------------------------
@pytest.mark.parametrize("text", [
    "اره", "آره!", "بله", "درسته", "درست است", "اوکی", "باشه", "خوبه",
    "حل کن", "حلش کن", "جواب بده", "جوابش رو بگو",
    "همه سوال ها رو جواب بده", "توضیح بده", "ساده‌تر توضیح بده",
    "مثال‌های بیشتری بزن", "جواب یک کلمه‌ای بگو", "فقط سوال ۱ رو بگو",
    "سوال ۴۲ رو حل کن", "می‌خوام باهام کار کنی", "اره حلش کن",
    "جواباشو بگو", "جواب ها شو می خوام",
])
def test_confirm_replies_are_not_sent_to_revise_reading(text):
    assert _classify_pending_reading_reply(text) == "confirm"


@pytest.mark.parametrize("text", [
    "این آونگ است نه فنر",
    "نه سوال اول ۳ هفتم هست",
    "عدد ۵ نیست ۱۵ است",
    "غلط خواندی، سوال دو ۷ است",
    "به جای ۳ باید ۴ باشد",
    "تصحیح: حالت دوم",
    "اشتباه خواندی",
    "درست نیست",
])
def test_real_ocr_corrections_always_take_the_revise_path(text):
    assert _classify_pending_reading_reply(text) == "correct"


# ---- unknown replies are decided by the model, not the word lists ----------
def test_unknown_affirmation_is_decided_by_the_model(monkeypatch):
    seen = {}

    def _model(text, reading=None):
        seen.update(text=text, reading=reading)
        return "confirm"

    monkeypatch.setattr(
        "backend.app.services.tutor_service.classify_reading_reply_model", _model)
    for text in ("برو جلو", "خب درسته", "اوکیه", "حله"):
        assert _classify_pending_reading_reply(text, READING) == "confirm"
    assert seen["text"] == "حله"
    assert seen["reading"] == READING


def test_unknown_reply_falls_back_when_model_is_unavailable(monkeypatch):
    monkeypatch.setattr(
        "backend.app.services.tutor_service.classify_reading_reply_model",
        lambda text, reading=None: None)
    assert _classify_pending_reading_reply("برو جلو", READING) == "correct"
    # obvious corrections still take the deterministic path
    assert _classify_pending_reading_reply("این اشتباه است", READING) == "correct"
    assert _classify_pending_reading_reply("آره", READING) == "confirm"


# ---- topic-based query construction ----------------------------------------
def test_office_words_are_stripped_and_topics_become_queries():
    queries = _retrieval_queries_for_reading(READING, "")
    joined = " ".join(queries)
    assert queries[:2] == ["مشتق و قاعدهٔ زنجیره‌ای", "حد و پیوستگی"]
    for banned in ("آزمون نهایی", "خرداد", "پاسخ تشریحی", "۱۴۰۴", "1404"):
        assert banned not in joined


def test_named_question_focuses_queries_on_that_question():
    queries = _retrieval_queries_for_reading(READING, "فقط سوال ۳ رو بگو")
    assert queries == ["شرط پیوستگی", "پیوستگی تابع"]


def test_question_number_in_persian_digits_matches():
    reading = dict(READING, questions=[
        {"num": "۴۲", "summary": "اتحاد مثلثاتی", "topic": "اتحادهای مثلثاتی"}])
    assert _retrieval_queries_for_reading(reading, "سوال ۴۲ رو حل کن") == [
        "اتحادهای مثلثاتی", "اتحاد مثلثاتی"]


def test_textbook_page_text_is_used_but_bounded():
    reading = {"kind": "textbook_page", "topics": ["فشار شاره‌ها"],
               "data": {"text": "متن صفحه " + "الف" * 500},
               "query": "فشار", "questions": []}
    queries = _retrieval_queries_for_reading(reading, "")
    assert queries[0] == "فشار شاره‌ها"
    page_query = next(q for q in queries if q.startswith("متن صفحه"))
    assert len(page_query) <= 300


# ---- grade choice -----------------------------------------------------------
def test_grade_hint_wins_over_the_profile_grade():
    assert TutorService._image_grade(READING, "", "ریاضی", "دوازدهم") == "10"


def test_grade_hint_other_searches_all_grades():
    reading = dict(READING, grade_hint="other")
    assert TutorService._image_grade(reading, "", "ریاضی", "دوازدهم") is None


def test_mentioned_grade_is_used_when_hint_is_missing():
    reading = dict(READING, grade_hint="")
    assert TutorService._image_grade(reading, "ریاضی (۲) مشتق", "ریاضی", "دوازدهم") == "11"


def test_profile_grade_is_the_default():
    reading = dict(READING, grade_hint="")
    assert TutorService._image_grade(reading, "این سوال را حل کن", "ریاضی", "دوازدهم") == "12"


# ---- next actions -----------------------------------------------------------
def test_multi_question_image_gets_next_question_actions():
    actions = TutorService._image_next_actions(READING)
    assert [a["label"] for a in actions] == ["بریم سؤال بعدی", "ساده‌تر توضیح بده"]


def test_single_question_image_gets_similar_example_actions():
    reading = dict(READING, questions=[READING["questions"][0]])
    actions = TutorService._image_next_actions(reading)
    assert [a["label"] for a in actions] == ["یک مثال مشابه حل کن", "ساده‌تر توضیح بده"]


# ---- dedicated image-teaching RAG method ------------------------------------
def _hit(cid="c1"):
    return {"payload": {"id": cid, "subject": "ریاضی", "book": "ریاضی ۱",
                        "grade": "10", "chapter": "4", "page_start": 13,
                        "normalized_text": "قاعدهٔ مشتق تابع توان"},
            "rerank_score": 0.9}


@pytest.fixture
def image_rag(monkeypatch):
    calls = {}

    def fake_multi(queries, store, rerank_query=None, **kwargs):
        calls.setdefault("queries", []).append(list(queries))
        calls.setdefault("where", []).append(kwargs.get("where"))
        calls.setdefault("k", []).append(kwargs.get("k"))
        calls.setdefault("n_dense", []).append(kwargs.get("n_dense"))
        if "hits" in calls:
            return list(calls["hits"])
        return [_hit()]

    monkeypatch.setattr(rag_mod, "retrieve_multi", fake_multi)
    return calls


def test_uncited_image_teaching_reply_is_direct_not_withheld(monkeypatch, image_rag):
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "مبحث: قاعدهٔ توان. اول توان را کم می‌کنیم چون...")
    out = TutorRagService(store=object()).generate_image_teaching_reply(
        "ریاضی", READING, queries=READING["topics"], grade="10")
    assert out["grounding_status"] == "direct"
    assert "پیدا نکردم" not in out["text"]
    assert "قاعدهٔ توان" in out["text"]
    assert out["evidence"] == {"sources": []}
    assert out["answer_meta"]["mode"] == "image_teaching"
    assert image_rag["k"][0] == 8 and image_rag["n_dense"][0] == 25


def test_cited_image_teaching_reply_stays_grounded_with_figures(monkeypatch, image_rag):
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "قاعدهٔ توان [منبع ۱] را به کار می‌بریم.")
    monkeypatch.setattr(TutorRagService, "attach_figures",
                        lambda self, text, sources: text + "\n\n![شکل](http://x/f.png)")
    out = TutorRagService(store=object()).generate_image_teaching_reply(
        "ریاضی", READING, queries=READING["topics"], grade="10")
    assert out["grounding_status"] == "grounded"
    assert out["sources"][0]["chunk_id"] == "c1"
    assert "![شکل]" in out["text"]
    assert out["answer_meta"]["mode"] == "image_teaching"


def test_no_hits_is_still_taught_directly(monkeypatch, image_rag):
    image_rag["hits"] = []
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "این سؤال دربارهٔ [منبع ۱] مشتق است؛ قاعده‌اش این است...")
    out = TutorRagService(store=object()).generate_image_teaching_reply(
        "ریاضی", READING, queries=READING["topics"], grade="10")
    assert out["grounding_status"] == "direct"
    assert "مشتق" in out["text"]
    assert "[منبع" not in out["text"]
    assert out["evidence"] == {"sources": []}


def test_grade_filtered_miss_falls_back_to_all_grades(monkeypatch, image_rag):
    calls = []
    monkeypatch.setattr(rag_mod, "retrieve_multi",
                        lambda queries, store, rerank_query=None, **kw:
                        (calls.append(kw.get("where")),
                         [] if len(calls) == 1 else [_hit()])[1])
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "توضیح [منبع ۱]")
    out = TutorRagService(store=object()).generate_image_teaching_reply(
        "ریاضی", READING, queries=READING["topics"], grade="10")
    assert len(calls) == 2
    assert calls[1] == {"subject": "ریاضی"}
    assert out["grounding_status"] == "grounded"
