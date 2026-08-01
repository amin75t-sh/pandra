#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic mastery scoring. AI may generate content, but never decides
how much a student has mastered a skill — this module is the only place a
mastery score or classification is computed, and it never calls the LLM."""
from dataclasses import dataclass
from typing import Literal

from backend.app.schemas.adaptive_learning import EvidenceKind

MasteryLabel = Literal["weak", "learning", "acceptable", "mastered"]

# Stronger evidence moves the score (and confidence) further per update, per
# 02-roadmap-mastery-and-adaptation.md's evidence-strength ordering:
# diagnostic < in-lesson micro-check < end-of-node assessment < final assessment.
WEIGHTS: dict[EvidenceKind, float] = {
    EvidenceKind.DIAGNOSTIC: 0.20,
    EvidenceKind.MICRO_CHECK: 0.30,
    EvidenceKind.NODE_ASSESSMENT: 0.45,
    EvidenceKind.FINAL_ASSESSMENT: 0.60,
}

_MASTERED_MIN_SCORE = 85.0
_MASTERED_MIN_CONFIDENCE = 0.70
_MASTERED_MIN_EVIDENCE = 2


@dataclass(frozen=True)
class MasteryState:
    score: float
    confidence: float
    evidence_count: int


def update_mastery(current: MasteryState, result_percent: float,
                   kind: EvidenceKind) -> MasteryState:
    """Blend a new graded result into the current mastery state. The result
    is weighted by how strong its evidence kind is; confidence only ever
    grows, and grows faster from stronger evidence."""
    result = min(100.0, max(0.0, result_percent))
    weight = WEIGHTS[kind]
    score = current.score * (1 - weight) + result * weight
    confidence = min(1.0, current.confidence + weight * (1 - current.confidence))
    return MasteryState(round(score, 2), round(confidence, 3), current.evidence_count + 1)


def classify_mastery(state: MasteryState) -> MasteryLabel:
    """A high score with too little confidence or evidence is not 'mastered'
    — it just means we haven't checked enough yet."""
    if (state.score >= _MASTERED_MIN_SCORE
            and state.confidence >= _MASTERED_MIN_CONFIDENCE
            and state.evidence_count >= _MASTERED_MIN_EVIDENCE):
        return "mastered"
    if state.score >= 70:
        return "acceptable"
    if state.score >= 40:
        return "learning"
    return "weak"
