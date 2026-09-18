#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic mastery scoring: boundaries, weighting, and recurrence."""
import pytest

from backend.app.schemas.adaptive_learning import EvidenceKind
from backend.app.services.mastery_service import (
    MasteryState, update_mastery, classify_mastery, WEIGHTS,
    initial_mastery_state)


def test_a_skill_with_no_evidence_is_not_weak():
    """`weak` drives adaptation to insert a remediation node, so a skill nobody
    has been tested on yet must not carry it. Starting the score at 0 made
    "not measured" indistinguishable from "measured and bad"."""
    assert classify_mastery(initial_mastery_state()) != "weak"


def test_labels_are_reachable_at_one_question_per_node():
    """A lesson emits exactly one question per node, so a skill collects ~2
    micro-checks in a session. The labels have to separate a student who
    answered them correctly from one who did not at that evidence volume."""
    def after(result_percent):
        state = initial_mastery_state()
        for _ in range(2):
            state = update_mastery(state, result_percent, EvidenceKind.MICRO_CHECK)
        return classify_mastery(state)

    assert after(100) == "acceptable"
    assert after(0) == "weak"


@pytest.mark.parametrize("score,confidence,label", [
    (39, .9, "weak"), (40, .9, "learning"), (70, .9, "acceptable"),
    (85, .4, "acceptable"), (85, .8, "mastered"),
])
def test_classification_requires_score_and_confidence(score, confidence, label):
    assert classify_mastery(MasteryState(score, confidence, 2)) == label


def test_mastered_requires_at_least_two_evidence_records():
    high_confidence_one_shot = MasteryState(90, 0.9, 1)
    assert classify_mastery(high_confidence_one_shot) == "acceptable"
    assert classify_mastery(MasteryState(90, 0.9, 2)) == "mastered"


def test_final_assessment_has_more_effect_than_diagnostic():
    base = MasteryState(50, 0, 0)
    diagnostic = update_mastery(base, 100, EvidenceKind.DIAGNOSTIC)
    final = update_mastery(base, 100, EvidenceKind.FINAL_ASSESSMENT)
    assert final.score > diagnostic.score
    assert final.confidence > diagnostic.confidence


def test_update_mastery_is_deterministic_and_bounded():
    base = MasteryState(50, 0.5, 3)
    a = update_mastery(base, 120, EvidenceKind.NODE_ASSESSMENT)  # out-of-range input
    b = update_mastery(base, 120, EvidenceKind.NODE_ASSESSMENT)
    assert a == b                     # pure function, no hidden state
    assert 0.0 <= a.score <= 100.0    # clamped even for a >100 input
    assert a.confidence <= 1.0
    assert a.evidence_count == base.evidence_count + 1


def test_weight_ordering_matches_evidence_strength():
    ordered = [EvidenceKind.DIAGNOSTIC, EvidenceKind.MICRO_CHECK,
              EvidenceKind.NODE_ASSESSMENT, EvidenceKind.FINAL_ASSESSMENT]
    weights = [WEIGHTS[k] for k in ordered]
    assert weights == sorted(weights)
