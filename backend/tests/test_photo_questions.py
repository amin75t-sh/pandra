#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 06: neutral photo reading, >15 question handling, and strict subject filtering."""
import types

import pytest

from ai.rag import vision
from backend.app.models.auth import User
from backend.app.services.image_reading_service import ImageUnreadable
from backend.app.services.primary.access import PrimaryDomainError


class _FakeAttachment:
    def __init__(self, att_id="att-1", mime="image/jpeg", sha256="a" * 64):
        self.id = att_id
        self.mime = mime
        self.sha256 = sha256


def test_mixed_page_respects_explicit_number(monkeypatch):
    from backend.app.services.photo_questions import read_for_routing, select_questions

    vision_calls = 0

    class _FakeReader:
        def read_neutral(self, user, attachment, *, user_text=""):
            nonlocal vision_calls
            vision_calls += 1
            return {
                "kind": "problem",
                "reading": "برگهٔ تمرین ترکیبی ریاضی و فیزیک",
                "subject": "",
                "grade_hint": "10",
                "topics": ["معادله", "نیرو"],
                "questions": [
                    {"id": "q-a", "num": "۱", "text": "معادله ۲x + 4 = 10 را حل کن.", "subject": "ریاضی", "unclear": False},
                    {"id": "q-b", "num": "۲", "text": "شتاب جسم را در فیزیک حساب کن.", "subject": "فیزیک", "unclear": False},
                    {"id": "q-c", "num": "۳", "text": "مقدار ۳x - 1 را برای x=5 بیاب.", "subject": "ریاضی", "unclear": False},
                ],
                "data": {},
                "verbatim": ["۱", "۲", "۳"],
                "query": "معادله و نیرو",
                "unclear": [],
            }

    user = User(id="u-hs", phone="+989120000601", display_name="مریم", grade="دهم", field="ریاضی و فیزیک")
    reading = read_for_routing(user, _FakeAttachment(), "تمرین‌ها را حل کن", reading_service=_FakeReader())

    selected_math = select_questions(reading, "تمرین‌ها را حل کن", "ریاضی")
    # Explicit request for question 2 (Persian, Arabic-Indic, or Latin digit) in ریاضی -> empty, NO substitution!
    requested_2_in_math = select_questions(reading, "فقط سؤال ۲", "ریاضی")
    requested_2_ar = select_questions(reading, "سؤال ٢", "ریاضی")
    requested_2_en = select_questions(reading, "سوال 2", "ریاضی")

    assert [q.number for q in selected_math] == ["۱", "۳"]
    assert requested_2_in_math == [] and vision_calls == 1
    assert requested_2_ar == [] and requested_2_en == []
    assert not any("فیزیک" in q.text for q in selected_math)


def test_legacy_single_question_unclear_and_long_worksheet():
    from backend.app.services.photo_questions import parse_photo_reading, select_questions

    # Legacy num/summary/topic format.
    legacy_raw = {
        "kind": "problem",
        "reading": "برگهٔ قدیمی",
        "subject": "ریاضی",
        "questions": [
            {"num": "1", "summary": "مشتق x^2 را بگیر", "topic": "مشتق"},
            {"num": "2", "summary": "قانون اهم", "topic": "مدار"},
        ],
        "unclear": ["2"],
    }
    legacy = parse_photo_reading(legacy_raw)
    assert len(legacy.questions) == 2
    assert legacy.questions[0].text == "مشتق x^2 را بگیر"
    assert legacy.questions[1].unclear is True
    assert select_questions(legacy, "", "ریاضی")[0].number == "1"

    # Single-question photo with empty questions list.
    single_raw = {
        "kind": "problem",
        "reading": "انتگرال sin(x) را محاسبه کن.",
        "subject": "ریاضی",
        "questions": [],
        "verbatim": ["∫sin(x)dx"],
        "unclear": [],
    }
    single = parse_photo_reading(single_raw)
    assert len(single.questions) == 1
    assert single.questions[0].text == "انتگرال sin(x) را محاسبه کن."
    assert single.questions[0].subject == "ریاضی"

    # Long worksheet (>15 items): vision._norm_questions must NOT truncate at 15.
    many = [
        {"num": str(i), "text": f"تمرین شماره {i}", "subject": "ریاضی", "unclear": False}
        for i in range(1, 21)
    ]
    normed = vision._norm_questions(many)
    assert len(normed) == 20
    assert normed[-1]["number"] == "20"
    assert normed[-1]["subject"] == "ریاضی"


def test_primary_neutral_vision_scope_and_unreadable(monkeypatch):
    from backend.app.services.photo_questions import read_for_routing
    from backend.app.services.primary.vision import PrimaryVisionService

    monkeypatch.setattr(
        "backend.app.services.attachment_store.read_bytes",
        lambda _id: b"\xff\xd8\xff\xe0",
    )

    class _FakeRelease:
        release_id = "rel-prim-1"

        def books(self):
            return ["primary_1405_405"]

        manifest = {"collections": {"math": {}}}

    s_ok = types.SimpleNamespace(
        PRIMARY_V2_ENABLED=True,
        PRIMARY_V2_RELEASE="rel-prim-1",
        PRIMARY_V2_GRADES="4",
        PRIMARY_V2_USER_IDS="*",
        PRIMARY_V2_OUTPUT_ROOT="",
    )
    user = User(id="u-p4", phone="+989120000602", display_name="آرش", grade="چهارم")

    # Disabled primary flag -> PrimaryDomainError (never falls back to V1).
    s_off = types.SimpleNamespace(**{**s_ok.__dict__, "PRIMARY_V2_ENABLED": False})
    with pytest.raises(PrimaryDomainError):
        PrimaryVisionService(provider=lambda m: "{}").read_primary_neutral(
            _FakeAttachment(), user=user, user_text="", settings_obj=s_off
        )

    # Readable neutral output preserves grade & release_id.
    def _ok_provider(messages):
        return (
            '{"kind":"problem","reading":"دو سؤال ریاضی و علوم","subject":"",'
            '"grade_hint":"چهارم","topics":["کسر"],"questions":['
            '{"num":"۱","text":"یک دوم به اضافه یک چهارم","subject":"ریاضی","unclear":false},'
            '{"num":"۲","text":"حالت‌های ماده را نام ببر","subject":"علوم تجربی","unclear":false}'
            '],"data":{},"verbatim":["۱/۲"],"query":"کسر","unclear":[]}'
        )

    out = PrimaryVisionService(provider=_ok_provider).read_primary_neutral(
        _FakeAttachment(),
        user=user,
        user_text="حل کن",
        settings_obj=s_ok,
        release_loader=lambda *_: _FakeRelease(),
    )
    assert out["source"]["grade"] == "4"
    assert out["source"]["release_id"] == "rel-prim-1"
    assert len(out["questions"]) == 2

    # Unreadable -> ImageUnreadable.
    with pytest.raises(ImageUnreadable):
        PrimaryVisionService(provider=lambda m: '{"kind":"unreadable"}').read_primary_neutral(
            _FakeAttachment(),
            user=user,
            user_text="",
            settings_obj=s_ok,
            release_loader=lambda *_: _FakeRelease(),
        )

    # Routing helper works for primary user too with injected reader.
    class _StubSvc:
        def read_neutral(self, u, att, *, user_text=""):
            return out

    pr = read_for_routing(user, _FakeAttachment(), "حل کن", reading_service=_StubSvc())
    assert len(pr.questions) == 2
