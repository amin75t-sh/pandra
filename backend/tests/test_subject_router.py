#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Subject/book retrieval router tests. Deterministic paths need no network; the
inference paths mock the LLM. Everything is re-grounded against real config books."""
import json
import pytest

import ai.rag.subject_router as SR
from ai.rag.subject_router import route
import ai.config as C

CHEM_BOOKS = {"shimi_10", "shimi_11", "shimi_12"}


def _fake_chat(payload_obj):
    """Return a function that ignores input and returns the given object as JSON."""
    def _f(messages, max_tokens=900, temperature=0.1):
        return json.dumps(payload_obj, ensure_ascii=False)
    return _f


# ---- deterministic: explicit selections ------------------------------------
def test_rule1_explicit_book():
    r = route("فصل اول", user_selected_book="شیمی ۳")
    assert r["status"] == "ready" and r["scope"] == "single_book"
    assert r["retrieval_filters"]["book_id"] == "shimi_12"
    assert r["retrieval_filters"]["subject"] == "شیمی"
    assert [b["book_id"] for b in r["selected_books"]] == ["shimi_12"]

def test_rule4_subject_plus_grade():
    r = route("فصل اول", user_selected_subject="شیمی", user_selected_grade="دهم")
    assert r["status"] == "ready" and r["scope"] == "single_book"
    assert r["retrieval_filters"]["book_id"] == "shimi_10"
    assert r["detected_grade"] == "10"

def test_rule2_subject_only_whole_collection():
    r = route("یک چیزی توضیح بده", user_selected_subject="chemistry")
    assert r["status"] == "ready" and r["scope"] == "whole_subject_collection"
    assert r["retrieval_filters"]["book_id"] == ""
    assert r["retrieval_filters"]["collection"] == "chemistry_books"
    assert {b["book_id"] for b in r["selected_books"]} == CHEM_BOOKS

def test_unavailable_subject_is_unsupported():
    r = route("نیرو و انرژی", user_selected_subject="فیزیک")
    assert r["status"] == "unsupported"
    assert "فیزیک" in r["reason"]
    assert r["selected_books"] == []

def test_invalid_grade_is_unsupported():
    r = route("x", user_selected_subject="شیمی", user_selected_grade="9")
    assert r["status"] == "unsupported"

def test_empty_query_no_selection_clarifies():
    r = route("")
    assert r["status"] == "needs_clarification"
    assert r["clarification_question"]

def test_retrieval_queries_are_normalized():
    r = route("اسید های آلی", user_selected_subject="شیمی")
    # plural gluing from the deterministic normalizer: "اسید های" -> "اسیدهای"
    assert any("اسیدهای" in q for q in r["retrieval_queries"])


# ---- inference paths (LLM mocked, then re-grounded) ------------------------
def test_concept_infers_available_subject(monkeypatch):
    monkeypatch.setattr(SR, "chat", _fake_chat({
        "type": "retrieval_route", "status": "ready", "detected_subject": "شیمی",
        "detected_grade": "", "scope": "whole_subject_collection",
        "selected_books": [], "reason": "مفهوم شیمیایی"}))
    r = route("استوکیومتری رو یاد بده")
    assert r["status"] == "ready" and r["scope"] == "whole_subject_collection"
    assert r["detected_subject"] == "شیمی"
    assert {b["book_id"] for b in r["selected_books"]} == CHEM_BOOKS

def test_concept_for_unavailable_subject_unsupported(monkeypatch):
    # model infers physics; physics has no books -> grounding forces unsupported
    monkeypatch.setattr(SR, "chat", _fake_chat({
        "type": "retrieval_route", "status": "ready", "detected_subject": "فیزیک",
        "scope": "whole_subject_collection", "selected_books": []}))
    r = route("نیرو و انرژی رو توضیح بده")
    assert r["status"] == "unsupported"
    assert "فیزیک" in r["reason"]

def test_ambiguous_query_clarifies(monkeypatch):
    monkeypatch.setattr(SR, "chat", _fake_chat({
        "type": "retrieval_route", "status": "needs_clarification",
        "clarification_question": "این فصل مربوط به کدام درس است؟"}))
    r = route("فصل ۲ رو بخونیم")
    assert r["status"] == "needs_clarification"
    assert r["clarification_question"] == "این فصل مربوط به کدام درس است؟"

def test_grade_only_ambiguous_clarifies(monkeypatch):
    monkeypatch.setattr(SR, "chat", _fake_chat({
        "type": "retrieval_route", "status": "needs_clarification",
        "clarification_question": "کدام درسِ پایهٔ یازدهم؟"}))
    r = route("پایه یازدهم", user_selected_grade="یازدهم")
    assert r["status"] == "needs_clarification"

def test_llm_cannot_inject_invented_book(monkeypatch):
    # model returns a fabricated book; grounding recomputes from real books only
    monkeypatch.setattr(SR, "chat", _fake_chat({
        "type": "retrieval_route", "status": "ready", "detected_subject": "شیمی",
        "scope": "whole_subject_collection",
        "selected_books": [{"book_id": "physics_99", "book": "فیزیک جعلی",
                            "subject": "فیزیک", "collection": "physics_books",
                            "grade": "12"}]}))
    r = route("ساختار لوویس")
    assert {b["book_id"] for b in r["selected_books"]} == CHEM_BOOKS
    assert all(b["subject"] == "شیمی" for b in r["selected_books"])

def test_math_subject_plus_grade_routes_to_math_collection():
    r = route("فصل مشتق", user_selected_subject="ریاضی", user_selected_grade="دوازدهم")
    assert r["status"] == "ready" and r["scope"] == "single_book"
    assert r["retrieval_filters"]["collection"] == "math_books"
    assert r["retrieval_filters"]["book_id"] == "riazi_12"
    assert r["detected_subject"] == "ریاضی"

def test_math_concept_now_available(monkeypatch):
    # math has books now -> a math concept routes to ready (not unsupported)
    monkeypatch.setattr(SR, "chat", _fake_chat({
        "type": "retrieval_route", "status": "ready", "detected_subject": "ریاضی",
        "scope": "whole_subject_collection", "selected_books": []}))
    r = route("مشتق رو توضیح بده")
    assert r["status"] == "ready"
    assert r["detected_collection"] == "math_books"
    assert {b["book_id"] for b in r["selected_books"]} == {"riazi_10", "riazi_11", "riazi_12"}

def test_multi_subject_downgrades_when_under_two_available(monkeypatch):
    monkeypatch.setattr(SR, "chat", _fake_chat({
        "type": "retrieval_route", "status": "ready", "scope": "multi_subject",
        "selected_books": [{"book_id": "shimi_12"}, {"book_id": "bio_11"}]}))
    r = route("مقایسه انرژی در فیزیک و زیست")
    assert r["status"] == "unsupported"      # only chemistry exists -> cannot compare
