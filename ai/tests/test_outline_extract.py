#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json

import pytest

from ai.outline.windows import ChapterPage
from ai.outline.extract import OutlineExtractError, build_messages, extract_window, parse_sections

WINDOW = [ChapterPage(10, "حرکت هماهنگ ساده ..."), ChapterPage(11, "آونگ ساده ...")]


def test_messages_label_every_page_so_the_model_can_cite_page_numbers():
    text = build_messages("فیزیک ۳", "نوسان و امواج", WINDOW)[-1]["content"]
    assert "[صفحه 10]" in text and "[صفحه 11]" in text and "نوسان و امواج" in text


def test_parse_keeps_only_well_formed_sections_inside_the_window():
    reply = "```json\n" + json.dumps({"sections": [
        {"title": "حرکت هماهنگ ساده", "page_start": 10, "page_end": 10, "concepts": ["دوره"]},
        {"title": "بیرون از پنجره", "page_start": 40, "page_end": 41, "concepts": ["x"]},
        {"title": "", "page_start": 11, "page_end": 11, "concepts": ["y"]},
        {"title": "آونگ ساده", "page_start": "11", "page_end": 11, "concepts": "نه لیست"},
    ]}, ensure_ascii=False) + "\n```"
    out = parse_sections(reply, {10, 11})
    assert out == [{"title": "حرکت هماهنگ ساده", "page_start": 10, "page_end": 10, "concepts": ["دوره"]},
                   {"title": "آونگ ساده", "page_start": 11, "page_end": 11, "concepts": []}]


def test_unparseable_or_empty_reply_raises():
    with pytest.raises(OutlineExtractError):
        parse_sections("متأسفم، نمی‌توانم", {10})
    with pytest.raises(OutlineExtractError):
        parse_sections('{"sections": []}', {10})


def test_extract_window_uses_the_injected_chat_function():
    seen = {}

    def fake_chat(messages, max_tokens, temperature):
        seen["max_tokens"], seen["temperature"] = max_tokens, temperature
        return json.dumps({"sections": [{"title": "آونگ ساده", "page_start": 11,
                                         "page_end": 11, "concepts": ["طول آونگ"]}]})

    assert extract_window("فیزیک ۳", "نوسان", WINDOW, fake_chat)[0]["title"] == "آونگ ساده"
    assert seen == {"max_tokens": 4000, "temperature": 0.0}
