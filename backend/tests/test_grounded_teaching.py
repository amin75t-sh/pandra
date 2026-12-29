#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 08: strictly textbook-grounded TeachingV1 generation and legacy fallback closure."""
import json
import types

import pytest

from backend.app.models.auth import User
from backend.app.models.tutor import TutorSession
from backend.app.schemas.teaching import StepRef
from backend.app.services.photo_questions import PhotoQuestion
from backend.app.services.tutor_rag_service import TutorRagService


def _hit(cid="c1", book="ریاضی ۱", grade="10", page=12, text="معادله خطی ax+b=0 با تقسیم بر a حل می‌شود"):
    return {
        "payload": {
            "id": cid,
            "subject": "ریاضی",
            "book": book,
            "source_kind": "official_textbook",
            "grade": grade,
            "chapter": "1",
            "page_start": page,
            "normalized_text": text,
        },
        "rerank_score": 0.92,
    }


def test_reject_wrong_book_and_preserve_good_card(monkeypatch):
    from backend.app.services.teaching_generator import generate_teaching

    general_knowledge_calls = 0

    class _FakeRag:
        def _search(self, subject, queries, rerank_q, plan, text, original_text, grade, field):
            if "معادله" in text:
                return [_hit()], ""
            # Second question has NO matching book chunk -> must NOT invoke LLM/general knowledge.
            return [], ""

        def attach_figures(self, text, sources):
            return text

    def _fake_llm(*, user, session, question, sources, tone_guidance, first_name, focus_text, history, notes):
        nonlocal general_knowledge_calls
        if not sources:
            general_knowledge_calls += 1
        return json.dumps(
            {
                "title": "حل معادله خطی",
                "steps": [
                    {"body": "دو طرف را ساده می‌کنیم تا x تنها شود [منبع 1].", "source_indices": [1]},
                    {"body": "ادعای بدون سند", "source_indices": [99]},
                ],
                "final": "x = 3",
                "suggestions": [
                    {"type": "similar_exercise", "label": "تمرین مشابه", "prompt": "یک تمرین مشابه بده"},
                    {"type": "simplify", "label": "ساده‌تر بگو", "prompt": "ساده‌تر توضیح بده"},
                    {"type": "worked_example", "label": "مثال دیگر", "prompt": "یک مثال دیگر حل کن"},
                    {"type": "quick_check", "label": "آزمون", "prompt": "یک سؤال بپرس"},
                ],
            },
            ensure_ascii=False,
        )

    user = User(id="u-1", phone="+989120000801", display_name="آرین راد", grade="دهم", field="ریاضی و فیزیک")
    session = TutorSession(id="s-1", user_id="u-1", subject="ریاضی", subject_en="math")
    questions = [
        PhotoQuestion(id="q-1", number="۱", text="معادله ۲x + 4 = 10 را حل کن", subject="ریاضی"),
        PhotoQuestion(id="q-2", number="۳", text="موضوعی خارج از کتاب درسی", subject="ریاضی"),
    ]

    result = generate_teaching(
        user=user,
        session=session,
        questions=questions,
        focus=None,
        rag=_FakeRag(),
        llm_fn=_fake_llm,
    )

    assert [c.status for c in result.cards] == ["solved", "insufficient"]
    assert result.cards[1].steps == [] and result.cards[1].final is None
    assert len(result.cards[0].suggestions) <= 3 and general_knowledge_calls == 0
    assert result.cards[0].steps[0].source_indices == [1]
    assert len(result.cards[0].steps) == 1  # fabricated source index 99 dropped


def test_uncited_card_demoted_unclear_skipped_and_grade_tone():
    from backend.app.services.teaching_generator import (
        generate_teaching_bundle,
        grade_tone_guidance,
    )

    llm_calls = 0

    class _FakeRag:
        def _search(self, subject, queries, rerank_q, plan, text, original_text, grade, field):
            return [_hit(cid="g-1", book="جغرافیای ایران", grade="10", page=48, text="درس ۵: آب‌وهوای ایران")], ""

        def attach_figures(self, text, sources):
            return text + "\n\n![نقشه](http://x/map.png)"

    def _uncited_llm(**kwargs):
        nonlocal llm_calls
        llm_calls += 1
        return json.dumps(
            {
                "title": "بدون ارجاع",
                "steps": [{"body": "توضیح بدون منبع", "source_indices": []}],
                "final": "جواب حدسی",
                "suggestions": [],
            },
            ensure_ascii=False,
        )

    user = User(id="u-2", phone="+989120000802", display_name="زهرا", grade="دهم", field="علوم انسانی")
    session = TutorSession(id="s-2", user_id="u-2", subject="جغرافیا", subject_en="geography")

    # Unclear question skips LLM completely.
    b_unclear = generate_teaching_bundle(
        user=user,
        session=session,
        questions=[PhotoQuestion(id="q-u", number="۱", text="؟؟؟", subject="جغرافیا", unclear=True)],
        rag=_FakeRag(),
        llm_fn=_uncited_llm,
    )
    assert b_unclear.teaching.cards[0].status == "unclear"
    assert llm_calls == 0

    # Uncited card demoted to insufficient with empty steps and final=None.
    b_uncited = generate_teaching_bundle(
        user=user,
        session=session,
        questions=[PhotoQuestion(id="q-1", number="۱", text="فهرست درس ۵ جغرافیای دهم", subject="جغرافیا")],
        rag=_FakeRag(),
        llm_fn=_uncited_llm,
    )
    assert b_uncited.teaching.cards[0].status == "insufficient"
    assert b_uncited.teaching.cards[0].steps == []
    assert b_uncited.teaching.cards[0].final is None
    assert b_uncited.grounding_status == "insufficient"
    assert llm_calls == 1

    # Valid textbook outline / figure + StepRef focus.
    seen_focus = {}

    def _good_llm(**kwargs):
        seen_focus["focus"] = kwargs["focus_text"]
        seen_focus["name"] = kwargs["first_name"]
        return json.dumps(
            {
                "title": "درس ۵ جغرافیای دهم",
                "steps": [{"body": "درس ۵ دربارهٔ آب‌وهوای ایران است [منبع 1].", "source_indices": [1]}],
                "final": "آب‌وهوای ایران — ص ۴۸",
                "suggestions": [],
            },
            ensure_ascii=False,
        )

    b_ok = generate_teaching_bundle(
        user=user,
        session=session,
        questions=[PhotoQuestion(id="q-geo", number="۱", text="درس ۵ جغرافیای دهم چیست؟", subject="جغرافیا")],
        focus=StepRef(message_id="m-prev", question_id="q-geo", step_id="st-1"),
        rag=_FakeRag(),
        llm_fn=_good_llm,
    )
    assert b_ok.grounding_status == "grounded"
    assert "![نقشه]" in b_ok.teaching.cards[0].steps[0].body
    assert seen_focus["name"] == "زهرا"
    assert "st-1" in seen_focus["focus"]

    assert grade_tone_guidance("سوم") != grade_tone_guidance("دوازدهم")


def test_legacy_image_teaching_fallbacks_closed(monkeypatch):
    import backend.app.services.tutor_rag_service as rag_mod
    import ai.rag.retrieve as retrieve_mod

    calls = []
    monkeypatch.setattr(
        rag_mod,
        "retrieve_multi",
        lambda queries, store, rerank_query=None, **kw: (calls.append(kw.get("where")), [])[1],
    )
    monkeypatch.setattr(
        retrieve_mod,
        "chat",
        lambda *a, **k: pytest.fail("chat must not run with zero textbook hits"),
    )

    rag = TutorRagService(store=object())
    out = rag.generate_image_teaching_reply(
        "ریاضی",
        {"reading": "تمرین", "topics": ["مشتق"], "query": "مشتق"},
        queries=["مشتق"],
        grade="10",
    )
    # No cross-grade fallback retry!
    assert len(calls) == 1
    assert out["grounding_status"] == "insufficient"
    assert out["sources"] == []
    assert out["evidence"] == {"sources": []}


def test_primary_teaching_stays_inside_sealed_scope():
    from backend.app.services.teaching_generator import generate_teaching_bundle

    scope_dict = {
        "grade": "4",
        "book_id": "primary_1405_405",
        "subject_id": "math",
        "release_id": "rel-1",
    }

    class _FakePrimaryTutor:
        def retrieve_for_teaching(self, scope, query):
            assert scope.book_id == "primary_1405_405"
            return [
                {
                    "chunk_id": "u-405-1",
                    "book_id": "primary_1405_405",
                    "subject": "ریاضی",
                    "book": "primary_1405_405",
                    "source_kind": "official_textbook",
                    "grade": "4",
                    "page_start": 10,
                    "content": "یک دوم برابر دو چهارم است.",
                }
            ]

        def generate_teaching_card_json(self, scope, **kwargs):
            assert kwargs["first_name"] == "علی"
            return json.dumps(
                {
                    "title": "کسرهای مساوی",
                    "steps": [{"body": "صورت و مخرج را در ۲ ضرب می‌کنیم [1].", "source_indices": [1]}],
                    "final": "۲/۴",
                    "suggestions": [],
                },
                ensure_ascii=False,
            )

    user = User(id="u-p", phone="+989120000803", display_name="علی رضایی", grade="چهارم")
    session = TutorSession(
        id="s-p",
        user_id="u-p",
        subject="ریاضی",
        subject_en="math",
        primary_scope=scope_dict,
    )
    bundle = generate_teaching_bundle(
        user=user,
        session=session,
        questions=[PhotoQuestion(id="q-p1", number="۱", text="کسر مساوی یک دوم چیست؟", subject="ریاضی")],
        primary_tutor=_FakePrimaryTutor(),
    )
    assert bundle.grounding_status == "grounded"
    assert bundle.teaching.cards[0].status == "solved"
    assert bundle.evidence["sources"][0]["book_id"] == "primary_1405_405"
