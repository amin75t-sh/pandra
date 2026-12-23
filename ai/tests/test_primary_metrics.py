#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T08: pilot metrics, gate and split-isolation contract."""
import json
from pathlib import Path

import pytest

from ai.primary.evaluation import (
    Metrics, gate, load_v1_scenarios, score, split_cases, validate_cases,
)

CASES_FIXTURE = Path(__file__).parent / "fixtures" / "primary" / "cases.json"


def _case(i, *, split="acceptance", exact=True, kind=None, grade="4", book="405",
          required_figures=None, forbidden=None, lesson_key=None):
    return {
        "case_id": f"c{i}", "split": split, "grade": grade, "subject_id": "math",
        "book_code": book, "prompt": f"سؤال {i}", "channel": "text",
        "expected_action": "answer",
        "accepted_spans": [{"book_code": book, "printed_page": 42,
                            "section": "تمرین", "exercise_no": str(i)}],
        "required_figures": list(required_figures or []),
        "forbidden_scopes": list(forbidden or ["505"]),
        "rubric": "grounded",
        "exact": exact,
        "kind": kind or ("topical" if not exact else "exact_page"),
        "lesson_key": lesson_key or f"L{i}",
    }


def _hit(i, *, book="primary_1405_405", grade="4", printed=42, ex=None,
         figures=None, unit=None):
    return {
        "unit_id": unit or f"u{i}", "book_id": book, "grade": grade,
        "printed_page": printed, "pdf_page": 48, "section": "تمرین",
        "exercise_no": str(i) if ex is None else str(ex),
        "figure_ids": list(figures or []),
    }


def test_primary_metrics_contract():
    cases = [_case(i) for i in range(1, 21)]
    # top-5: 18/20 hit
    results18 = []
    for i in range(1, 21):
        hit = _hit(i) if i <= 18 else _hit(999)
        results18.append({"case_id": f"c{i}", "action": "answer", "hits": [hit],
                          "context": []})
    scores = score(cases, results18)
    assert scores.top5_before_parent == 0.9
    assert scores.answerable_cases == 20 and scores.top5_hits == 18

    # exact first: 19/20 first match (one case matches at rank 2)
    results19 = []
    for i in range(1, 21):
        if i == 20:
            hits = [_hit(999), _hit(i)]
        else:
            hits = [_hit(i)]
        results19.append({"case_id": f"c{i}", "action": "answer", "hits": hits,
                          "context": []})
    scores_exact = score(cases, results19)
    assert scores_exact.exact_first == 0.95
    assert gate(scores_exact, baseline={"sha256": "x"}) is True

    one_cross_scope_hit = score(
        cases[:1],
        [{"case_id": "c1", "action": "answer",
          "hits": [_hit(1, book="primary_1405_505", grade="5")], "context": []}],
        baseline={"sha256": "x"})
    assert one_cross_scope_hit.cross_scope_hits >= 1
    assert not gate(one_cross_scope_hit)

    missing_baseline = score(cases, results19, baseline=None)
    assert missing_baseline.baseline_missing is True
    assert not gate(missing_baseline)
    assert not gate(missing_baseline, baseline={"missing": True})


def test_empty_answer_and_parent_only_are_not_successes():
    case = _case(1)
    empty = score([case], [{"case_id": "c1", "action": "answer", "hits": [_hit(1)],
                            "context": [], "answer": "   "}], baseline={"sha256": "x"})
    assert empty.empty_answers == 1
    assert empty.answer_ok_rate == 0.0
    assert not gate(empty)

    parent_only = score([case], [{
        "case_id": "c1", "action": "answer", "hits": [], "answer": "پاسخ",
        "context": [{"role": "parent", "book_id": "primary_1405_405", "grade": "4",
                     "printed_page": 42, "section": "تمرین", "exercise_no": "1"}],
    }], baseline={"sha256": "x"})
    assert parent_only.top5_before_parent == 0.0
    assert parent_only.parent_only_hits == 1
    assert not gate(parent_only)


def test_empty_subgroup_is_none_not_fake_coverage():
    scores = score([], [])
    assert scores.top5_before_parent is None
    assert scores.exact_first is None
    assert scores.per_book == {}
    assert not gate(scores, baseline={"sha256": "x"})

    neg = dict(_case(1), expected_action="insufficient", accepted_spans=[],
               exact=False, kind="negative")
    scores2 = score([neg], [{"case_id": "c1", "action": "insufficient", "hits": [],
                             "context": []}], baseline={"sha256": "x"})
    assert scores2.answerable_cases == 0
    assert scores2.per_book["405"]["top5_rate"] is None
    assert scores2.per_grade["4"]["top5_rate"] is None
    assert not gate(scores2)


def test_visual_required_figure_and_cross_level_gate():
    case = _case(1, required_figures=["fig-x"])
    missing = score([case], [{"case_id": "c1", "action": "answer",
                              "hits": [_hit(1)], "context": [], "answer": "ok"}],
                    baseline={"sha256": "x"})
    assert missing.visual_accuracy == 0.0
    assert missing.required_figure_missing == 1
    assert not gate(missing)

    present = score([case], [{"case_id": "c1", "action": "answer",
                              "hits": [_hit(1, figures=["fig-x"])],
                              "context": [], "answer": "ok"}],
                    baseline={"sha256": "x"})
    assert present.visual_accuracy == 1.0
    assert gate(present, baseline={"sha256": "x"}) is True

    cross_level = score([case], [{"case_id": "c1", "action": "answer",
                                  "hits": [_hit(1, book="riazi_12", grade="12",
                                                figures=["fig-x"])],
                                  "context": []}], baseline={"sha256": "x"})
    assert cross_level.cross_level_hits >= 1
    assert not gate(cross_level)


def test_lesson_split_overlap_rejected():
    a = _case(1, split="tuning", lesson_key="405:lesson-1")
    b = _case(2, split="acceptance", lesson_key="405:lesson-1")
    with pytest.raises(ValueError):
        score([a, b], [])
    c = _case(1, split="tuning", lesson_key="405:lesson-2")
    c["prompt"] = "یک سؤال تکراری"
    d = _case(2, split="acceptance", lesson_key="405:lesson-3")
    d["prompt"] = "یک سؤال تکراری"
    with pytest.raises(ValueError):
        validate_cases([c, d])


def test_authored_pilot_cases_fixture():
    cases = json.loads(CASES_FIXTURE.read_text(encoding="utf-8"))
    validate_cases(cases)
    tuning = split_cases(cases, "tuning")
    acceptance = split_cases(cases, "acceptance")
    assert len(tuning) == 40
    assert len(acceptance) == 160
    assert len({c["case_id"] for c in cases}) == 200
    required = {"case_id", "split", "grade", "subject_id", "book_code", "prompt",
                "channel", "expected_action", "accepted_spans", "required_figures",
                "forbidden_scopes", "rubric"}
    for c in cases:
        assert required <= set(c)
        assert c["book_code"] not in c["forbidden_scopes"]
    for split, expected_n in (("tuning", 10), ("acceptance", 40)):
        for code in ("306", "405", "503", "607"):
            assert sum(1 for c in cases if c["split"] == split
                       and c["book_code"] == code) == expected_n
    for code in ("306", "405", "503", "607"):
        acc = [c for c in acceptance if c["book_code"] == code]
        assert sum(1 for c in acc if c["kind"] == "topical") == 15
        assert sum(1 for c in acc if c["kind"] == "exact_page") == 10
        assert sum(1 for c in acc if c["kind"] == "exercise_visual") == 10
        assert sum(1 for c in acc if c["kind"] == "negative") == 5
        # known failure debug samples never appear in blind acceptance
        for c in acc:
            for span in c["accepted_spans"]:
                assert not (code == "405" and span.get("printed_page") == 42
                            and str(span.get("exercise_no")) == "2")
                assert not (code == "306" and span.get("pdf_page") == 51)
            assert "ریاضی سوم دبستان" not in c["prompt"]
            assert "ریاضی ۳ دبستان" not in c["prompt"]
            assert "فارسی سوم" not in c["prompt"]
            assert "نگارش پایه ۳" not in c["prompt"]
            assert "کدام شکل از نصف کوچک‌تر است" not in c["prompt"]
            assert "چرا در بطری بالایی قطره تشکیل شد" not in c["prompt"]
        assert sum(1 for c in acc if c["required_figures"]) >= 1
    # V1 guard fixture remains intact
    assert len(load_v1_scenarios()) == 90
