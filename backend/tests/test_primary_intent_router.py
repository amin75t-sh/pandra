#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 turn router: deterministic, no provider call.

Greetings/chitchat never hit textbook retrieval, follow-ups continue the chat
directly, and real textbook questions stay on the grounded RAG path.
"""
from ai.primary.intent import (
    FOLLOWUP, RAG_QUESTION, ROADMAP_REQUEST, UNRELATED, classify)


def test_greeting_is_unrelated():
    assert classify("سلام خوبی؟")["intent"] == UNRELATED
    assert classify("مرسی")["intent"] == UNRELATED
    assert classify("تو کی هستی؟")["intent"] == UNRELATED


def test_greeting_followed_by_real_question_stays_rag():
    assert classify("خوبی فصل اول کتابم چیه")["intent"] == RAG_QUESTION


def test_textbook_question_is_rag():
    assert classify("تمرین ۲ صفحه ۴۲")["intent"] == RAG_QUESTION


def test_teach_me_followup_needs_history():
    history = [{"role": "assistant", "content": "نصف کوچک‌تر است [1]."}]
    assert classify("بهم یادش بده", history=history)["intent"] == FOLLOWUP
    assert classify("ساده‌تر توضیح بده", history=history)["intent"] == FOLLOWUP
    assert classify("بهم یادش بده", history=[])["intent"] == RAG_QUESTION


def test_roadmap_request_is_routed_without_rag():
    assert classify("یک درسنامه برای کسرها بساز")["intent"] == ROADMAP_REQUEST
