#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The closed registry of gated feature keys.

Closed on purpose. Staff author plans in the admin panel, and a typo'd key in a
plan's `limits` would otherwise read as "key absent" — which *is* a hard lock —
and silently take a feature away. PlanView validates against FEATURE_KEYS so the
typo raises at save time instead.
"""

TUTOR_MESSAGE = "tutor.message"
TUTOR_IMAGE_READ = "tutor.image_read"
ROADMAP_GENERATE = "roadmap.generate"
ROADMAP_NODE = "roadmap.node"
ADAPTIVE_GENERATE = "adaptive.generate"
DAILY_CHALLENGE = "daily_challenge"
FINAL_EXAM_OPEN = "final_exam.open"

FEATURE_KEYS = frozenset({
    TUTOR_MESSAGE, TUTOR_IMAGE_READ, ROADMAP_GENERATE,
    ROADMAP_NODE, ADAPTIVE_GENERATE, DAILY_CHALLENGE, FINAL_EXAM_OPEN,
})

# Features that may carry a bamboo price. The daily challenge is a product
# rule, not a gap: it belongs to the plans and is never sold for bamboo
# (its route is also check-only, so a price would never be charged).
CREDIT_CHARGEABLE_KEYS = frozenset(FEATURE_KEYS - {DAILY_CHALLENGE})

# Open features a bamboo-mode plan lets through without a bamboo price. Any
# other open feature with no price row is refused (fail closed), so a price
# row left out can never become unlimited AI usage. Opening a final exam is a
# plan gate, not AI usage: the exam's own buttons are charged as tutor turns.
FREE_WHEN_UNPRICED = frozenset({DAILY_CHALLENGE, FINAL_EXAM_OPEN})

# Used in the 402 message and in the admin panel's column labels.
FEATURE_LABELS_FA = {
    TUTOR_MESSAGE: "گفتگو با پاندرابات",
    TUTOR_IMAGE_READ: "خواندن تصویر",
    ROADMAP_GENERATE: "ساخت نقشهٔ راه",
    ROADMAP_NODE: "درس و آزمون نقشهٔ راه",
    ADAPTIVE_GENERATE: "یادگیری تطبیقی",
    DAILY_CHALLENGE: "چالش روزانه",
    FINAL_EXAM_OPEN: "امتحان‌های نهایی",
}
