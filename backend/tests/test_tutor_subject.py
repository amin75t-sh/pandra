#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 05: Jev closed-set subject routing, manual override, and safe fallbacks."""
import math

import pytest

from backend.app.schemas.tutor import SubjectInfo


def _catalog():
    return [
        SubjectInfo(subject="ریاضی", subject_en="math", available=True, for_learner=True),
        SubjectInfo(subject="فیزیک", subject_en="physics", available=True, for_learner=True),
        SubjectInfo(subject="شیمی", subject_en="chemistry", available=True, for_learner=True),
        SubjectInfo(subject="زیست", subject_en="biology", available=True, for_learner=False),
        SubjectInfo(subject="نجوم", subject_en="astronomy", available=False, for_learner=True),
    ]


def test_closed_set_and_manual_override():
    from backend.app.services.tutor_subject import choose_subject

    candidates = _catalog()
    calls_with_override = 0

    def _never_called(state, questions):
        nonlocal calls_with_override
        calls_with_override += 1
        raise AssertionError("decide must not be called when manual override is given")

    manual = choose_subject(
        "هر متنی", candidates, manual="chemistry", current=None, decide_fn=_never_called
    )

    # Tie between math and physics -> needs_subject.
    def _tie(state, questions):
        assert set(questions.keys()) == {"s0", "s1", "s2"}
        assert all(q["type"] == "noul" for q in questions.values())
        assert "student_input" in state
        return {
            "s0": {"type": "noul", "noul": 0.71},
            "s1": {"type": "noul", "noul": 0.68},
            "s2": {"type": "noul", "noul": 0.12},
        }

    tie = choose_subject("سؤال دوپهلو", candidates, manual=None, current=None, decide_fn=_tie)

    # Outage -> needs_subject (safe manual fallback).
    def _outage(state, questions):
        raise RuntimeError("jev unreachable")

    outage = choose_subject("یک سؤال", candidates, manual=None, current=None, decide_fn=_outage)

    # Clear off-topic in active ریاضی chat -> mismatch pointing at شیمی.
    def _off_topic(state, questions):
        return {
            "s0": {"type": "noul", "noul": 0.08},
            "s1": {"type": "noul", "noul": 0.14},
            "s2": {"type": "noul", "noul": 0.89},
        }

    off_topic = choose_subject(
        "موازنه واکنش شیمیایی H2 + O2",
        candidates,
        manual=None,
        current="ریاضی",
        decide_fn=_off_topic,
    )

    assert (manual.kind, manual.subject, calls_with_override) == ("selected", "شیمی", 0)
    assert [tie.kind, outage.kind, off_topic.kind] == ["needs_subject", "needs_subject", "mismatch"]
    assert off_topic.subject == "شیمی"
    assert set(tie.choices) == {"ریاضی", "فیزیک", "شیمی"}
    assert "زیست" not in tie.choices and "نجوم" not in tie.choices


def test_disallowed_manual_override_and_malformed_jev_and_followups():
    from backend.app.services.tutor_subject import choose_subject

    candidates = _catalog()
    called = 0

    def _spy(state, questions):
        nonlocal called
        called += 1
        return {"s0": {"type": "noul", "noul": 0.9}}

    # Manual override outside allowed catalog -> needs_subject, 0 Jev calls.
    bad_manual = choose_subject("متن", candidates, manual="زیست", current=None, decide_fn=_spy)
    assert bad_manual.kind == "needs_subject" and bad_manual.subject is None
    assert called == 0

    # Ambiguous follow-up in active chat keeps current without switching.
    for followup in ("چرا؟", "ساده‌تر بگو", "ادامه بده"):
        res = choose_subject(
            followup,
            candidates,
            manual=None,
            current="فیزیک",
            decide_fn=lambda s, q: {
                "s0": {"type": "noul", "noul": 0.25},
                "s1": {"type": "noul", "noul": 0.28},
                "s2": {"type": "noul", "noul": 0.20},
            },
        )
        assert res.kind == "selected" and res.subject == "فیزیک"

    # Malformed responses: missing key, NaN, out-of-range, wrong type.
    malformed_cases = [
        {"s0": {"type": "noul", "noul": 0.9}},  # missing s1/s2
        {"s0": {"type": "noul", "noul": math.nan}, "s1": {"type": "noul", "noul": 0.1}, "s2": {"type": "noul", "noul": 0.1}},
        {"s0": {"type": "noul", "noul": 1.5}, "s1": {"type": "noul", "noul": 0.1}, "s2": {"type": "noul", "noul": 0.1}},
        {"s0": {"type": "noul", "noul": -0.2}, "s1": {"type": "noul", "noul": 0.1}, "s2": {"type": "noul", "noul": 0.1}},
        {"s0": {"type": "noul", "noul": "high"}, "s1": {"type": "noul", "noul": 0.1}, "s2": {"type": "noul", "noul": 0.1}},
    ]
    for bad in malformed_cases:
        new_chat = choose_subject("سؤال", candidates, manual=None, current=None, decide_fn=lambda s, q, b=bad: b)
        active_chat = choose_subject("سؤال", candidates, manual=None, current="ریاضی", decide_fn=lambda s, q, b=bad: b)
        assert new_chat.kind == "needs_subject"
        assert active_chat.kind == "selected" and active_chat.subject == "ریاضی"


@pytest.mark.parametrize(
    "kind,text,probs,expected_kind,expected_subject",
    [
        ("text", "مشتق تابع sin(x) را حساب کن", [0.91, 0.12, 0.05], "selected", "ریاضی"),
        ("voice", "معلم گفت قانون دوم نیوتن اف مساوی ام آ", [0.15, 0.88, 0.07], "selected", "فیزیک"),
        ("ocr", "محلول با pH برابر ۳ و غلظت یون هیدروژن", [0.06, 0.11, 0.93], "selected", "شیمی"),
        ("overlap_ambig", "انرژی گرمایی و تغییر دما در یک آزمایش", [0.08, 0.56, 0.52], "needs_subject", None),
        ("overlap_clear", "آنتالپی واکنش سوختن متان", [0.05, 0.30, 0.84], "selected", "شیمی"),
    ],
)
def test_labeled_samples_with_fake_jev(kind, text, probs, expected_kind, expected_subject):
    from backend.app.services.tutor_subject import choose_subject

    candidates = _catalog()

    def _fake(state, questions):
        assert state["student_input"] == text
        return {f"s{i}": {"type": "noul", "noul": p} for i, p in enumerate(probs)}

    decision = choose_subject(text, candidates, manual=None, current=None, decide_fn=_fake)
    assert decision.kind == expected_kind, kind
    assert decision.subject == expected_subject, kind
