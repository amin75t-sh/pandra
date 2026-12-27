#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Model-based confirm/correct classifier for a pending image-reading card."""
import json

import pytest

import backend.app.services.reading_reply_router as router

READING = {
    "kind": "problem",
    "reading": "نمودار فنر با عدد ۱۰",
    "subject": "فیزیک",
    "topics": ["نیروی فنر"],
    "questions": [{"num": "۱", "summary": "نیروی فنر", "topic": "فنر"}],
    "verbatim": ["زمان (s)", "10"],
    "query": "نمودار نیروی فنر",
}


def test_model_classifies_an_ambiguous_confirmation(monkeypatch):
    seen = {}

    def _chat(messages, max_tokens=150, temperature=0.0):
        seen["messages"] = messages
        return json.dumps({"action": "confirm", "reason": "دارد تأیید می‌کند"})

    monkeypatch.setattr(router, "chat", _chat)
    assert router.classify("برو جلو", READING) == "confirm"
    user = seen["messages"][1]["content"]
    assert "برو جلو" in user
    assert "نمودار فنر" in user  # the model sees the pending reading


def test_model_classifies_a_correction(monkeypatch):
    monkeypatch.setattr(
        router, "chat",
        lambda *a, **k: json.dumps({"action": "correct", "reason": "اصلاح عدد"}))
    assert router.classify("عددش ۱۰ نیست، ۲۰ است", READING) == "correct"


def test_unusable_model_output_returns_none(monkeypatch):
    monkeypatch.setattr(router, "chat", lambda *a, **k: "not json at all")
    assert router.classify("برو جلو", READING) is None


def test_unknown_model_action_returns_none(monkeypatch):
    monkeypatch.setattr(router, "chat",
                        lambda *a, **k: json.dumps({"action": "maybe"}))
    assert router.classify("برو جلو", READING) is None


def test_model_failure_returns_none(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(router, "chat", _boom)
    assert router.classify("برو جلو", READING) is None
