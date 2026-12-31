#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 turn router: model-classified like V1's intent router.

There is no greeting/followup word list — any odd message is judged by the
router model; these tests mock the model call so no network is touched.
"""
import json

import pytest

import ai.primary.intent as PI
from ai.primary.intent import (
    FOLLOWUP, OFF_SUBJECT, QUIZ_REQUEST, RAG_QUESTION, ROADMAP_REQUEST,
    UNRELATED, PlannerUnavailable, classify)


def _fake_chat(payload, seen=None):
    def _f(messages, max_tokens=200, temperature=0.0):
        if seen is not None:
            seen["messages"] = messages
        return json.dumps(payload, ensure_ascii=False)
    return _f


def test_arbitrary_message_is_classified_by_the_model(monkeypatch):
    seen = {}
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "unrelated", "standalone_query": "سلام عزیزممممم",
         "reason": "احوال‌پرسی"}, seen))
    r = classify("سلام عزیزممممم", history=[], subject="ریاضی",
                 grade="چهارم", book="primary_1405_405")
    assert r["intent"] == UNRELATED
    system = seen["messages"][0]["content"]
    user = seen["messages"][1]["content"]
    assert "دبستان" in system
    assert "سلام عزیزممممم" in user
    assert "ریاضی" in user and "چهارم" in user


def test_followup_with_history_comes_from_model(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "followup", "standalone_query": "بهم یادش بده",
         "reason": "ادامهٔ جواب قبلی"}))
    history = [{"role": "assistant", "content": "نصف کوچک‌تر است [1]."}]
    r = classify("بهم یادش بده", history=history, subject="ریاضی")
    assert r["intent"] == FOLLOWUP
    assert r["standalone_query"] == "بهم یادش بده"


def test_rag_question_keeps_standalone_rewrite(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": "یک مثال از کسرها بده",
         "reason": "پرسش مستقل"}))
    r = classify("یک مثال بده", history=[{"role": "user", "content": "کسر"}],
                 subject="ریاضی")
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "یک مثال از کسرها بده"


def test_quiz_request_keeps_difficulty_and_topic(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "quiz_request", "standalone_query": "یک سؤال سخت‌تر از من بپرس",
         "topic": "نصف و کسر", "difficulty": "hard", "reason": "آزمون"}))
    r = classify("یک سؤال سخت‌تر از من بپرس", subject="ریاضی")
    assert r["intent"] == QUIZ_REQUEST
    assert r["difficulty"] == "hard"
    assert r["topic"] == "نصف و کسر"


def test_off_subject_keeps_detected_subject(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "off_subject", "standalone_query": "قانون نیوتن چیه؟",
         "detected_subject": "علوم", "reason": "درس دیگر"}))
    r = classify("قانون نیوتن چیه؟", subject="ریاضی")
    assert r["intent"] == OFF_SUBJECT
    assert r["detected_subject"] == "علوم"


def test_roadmap_request_keeps_topic(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "roadmap_request", "standalone_query": "یک درسنامه برای کسرها بساز",
         "topic": "کسرها", "reason": "درخواست درسنامه"}))
    r = classify("یک درسنامه برای کسرها بساز", subject="ریاضی")
    assert r["intent"] == ROADMAP_REQUEST
    assert r["topic"] == "کسرها"


def test_empty_message_skips_the_model(monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("empty message must not call the model")
    monkeypatch.setattr(PI, "chat", _boom)
    assert classify("")["intent"] == RAG_QUESTION


def test_unknown_intent_falls_back_to_rag(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat({"intent": "nonsense"}))
    r = classify("کسر چیست؟", history=[{"role": "user", "content": "x"}])
    assert r["intent"] == RAG_QUESTION


def test_router_failure_without_history_falls_back_to_rag(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(PI, "chat", _boom)
    assert classify("کسر چیست؟")["intent"] == RAG_QUESTION


def test_router_failure_with_history_raises_planner_unavailable(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(PI, "chat", _boom)
    with pytest.raises(PlannerUnavailable):
        classify("ساده‌تر بگو", history=[{"role": "assistant", "content": "x"}])


def test_quiz_plan_slots_are_grounded(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat({
        "intent": "quiz_request", "standalone_query": "چند سؤال از درس اول بپرس",
        "topic": "درس اول", "source_kind": "lesson", "source_number": "۱",
        "count": 3, "reason": "سؤال‌سازی"}))
    r = classify("از درس اول چند سؤال درک مطلب بپرس", subject="فارسی",
                 grade="سوم", book="primary_1405_303")
    assert r["intent"] == QUIZ_REQUEST
    assert r["source_kind"] == "lesson"
    assert r["source_number"] == 1
    assert r["range_from"] is None and r["range_to"] is None
    assert r["count"] == 3
    assert r["topic"] == "درس اول"


def test_book_overview_plan_with_reversed_range_is_normalized(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat({
        "intent": "book_overview", "standalone_query": "",
        "source_kind": "lesson", "range_from": 9, "range_to": 1,
        "reason": "فهرست درس‌ها"}))
    r = classify("از درس اول تا نهم", subject="فارسی", grade="سوم")
    assert r["intent"] == PI.BOOK_OVERVIEW
    assert r["source_kind"] == "lesson"
    assert r["range_from"] == 1 and r["range_to"] == 9
    assert r["standalone_query"]  # never empty


def test_plan_slots_drop_bad_values_and_clamp_count(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat({
        "intent": "quiz_request", "standalone_query": "سؤال بده",
        "source_kind": "page", "source_number": True, "count": 99}))
    r = classify("سؤال بده", subject="ریاضی")
    assert r["source_kind"] == ""
    assert r["source_number"] is None
    assert r["count"] == 5

    monkeypatch.setattr(PI, "chat", _fake_chat({
        "intent": "quiz_request", "standalone_query": "سؤال بده", "count": 0}))
    assert classify("سؤال بده", subject="ریاضی")["count"] == 1


def test_plan_fields_have_safe_defaults(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": "کسر چیست؟", "reason": "x"}))
    r = classify("کسر چیست؟", subject="ریاضی")
    assert r["source_kind"] == ""
    assert r["source_number"] is None and r["range_from"] is None
    assert r["range_to"] is None and r["count"] is None


def test_rag_question_answer_style_chat_steps_and_default(monkeypatch):
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": "کسر چیست؟",
         "answer_style": "chat", "reason": "تعریف"}))
    r = classify("کسر چیه", subject="ریاضی")
    assert r["answer_style"] == "chat"

    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": "تمرین را حل کن",
         "answer_style": "steps", "reason": "حل مسئله"}))
    assert classify("این تمرین رو حل کن", subject="ریاضی")["answer_style"] == "steps"

    # Missing or garbled style defaults to the lighter plain-chat answer.
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": "کسر چیست؟",
         "answer_style": "fancy"}))
    assert classify("کسر چیه", subject="ریاضی")["answer_style"] == "chat"
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": "کسر چیست؟"}))
    assert classify("کسر چیه", subject="ریاضی")["answer_style"] == "chat"
    monkeypatch.setattr(PI, "chat", _fake_chat(
        {"intent": "followup", "standalone_query": "بیشتر توضیح بده"}))
    assert classify("بیشتر توضیح بده", history=[{"role": "user", "content": "x"}])["answer_style"] == ""
