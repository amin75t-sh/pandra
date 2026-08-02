#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Level & XP rules — the server-side source of truth (spec §5, §6, §16).

Kept out of the frontend deliberately: thresholds and per-event XP values can be
tuned here without a client release. The awarding service reads XP amounts from
`XP_VALUES` (the client never submits an amount) and derives the level from
`LEVEL_MIN_XP` (the client never edits the level).
"""
from typing import Optional

# Cumulative XP required to be AT each level. Index i -> level (i+1). `total_xp` is
# cumulative and never decreases (spec §5), so the level is the highest tier whose
# minimum the learner has reached.
LEVEL_MIN_XP = [0, 100, 250, 450, 700, 1000, 1400, 1850, 2350, 3000]
MAX_LEVEL = len(LEVEL_MIN_XP)   # 10

# Default XP per validated event type (spec §6). `daily_streak_bonus` is a range
# in the spec (5–20 by milestone); MVP awards the floor and the streak-milestone
# logic may scale it later.
XP_VALUES = {
    "exercise_correct_easy": 8,
    "exercise_correct_medium": 12,
    "exercise_correct_hard": 20,
    "mistake_corrected": 15,
    "lesson_completed": 30,
    "daily_challenge_completed": 40,
    "daily_streak_bonus": 5,
    # A focus session only earns XP when it runs to completion; the awarding call
    # is keyed on the session id so a replayed "completed" PATCH can't pay twice.
    "focus_session_completed": 25,
}

# Streak-milestone bonus overrides (day count -> XP). Non-milestone qualifying days
# grant the base `daily_streak_bonus`. Capped at 20 per the spec range.
STREAK_MILESTONE_BONUS = {3: 10, 7: 15, 14: 20, 30: 20}


def xp_for_event(event_type: str) -> Optional[int]:
    """Server-side XP for an event type, or None if the type is unknown (rejected)."""
    return XP_VALUES.get(event_type)


def level_for_xp(total_xp: int) -> int:
    """Highest level whose cumulative minimum `total_xp` has reached (1..MAX_LEVEL)."""
    level = 1
    for i, min_xp in enumerate(LEVEL_MIN_XP):
        if total_xp >= min_xp:
            level = i + 1
        else:
            break
    return level


def level_min_xp(level: int) -> int:
    """Cumulative XP at which `level` begins."""
    level = max(1, min(level, MAX_LEVEL))
    return LEVEL_MIN_XP[level - 1]


def next_level_min_xp(level: int) -> Optional[int]:
    """Cumulative XP at which the NEXT level begins, or None at the max level."""
    if level >= MAX_LEVEL:
        return None
    return LEVEL_MIN_XP[level]


def xp_to_next_level(total_xp: int) -> Optional[int]:
    """XP remaining to reach the next level, or None once at the max level."""
    nxt = next_level_min_xp(level_for_xp(total_xp))
    return None if nxt is None else max(0, nxt - total_xp)


def level_title(level: int) -> str:
    """Human-readable level title (Persian). Kept generic so product can rename
    without touching logic; override this map when copy is finalised."""
    return f"سطح {level}"


# ---- achievements -----------------------------------------------------------
# The badge catalogue lives server-side for the same reason the XP table does:
# the client must not be able to invent an achievement or decide it earned one.
# Each entry carries the icon name the frontend's AppIcon already knows, plus a
# `rule` key naming the stat that unlocks it and the threshold to clear.
BADGE_CATALOGUE = [
    {"code": "streak_3",    "label": "روند ۳ روزه",       "icon": "flame",   "rule": "longest_streak_days", "threshold": 3},
    {"code": "streak_10",   "label": "روند ۱۰ روزه",      "icon": "flame",   "rule": "longest_streak_days", "threshold": 10},
    {"code": "first_lesson", "label": "اولین درس کامل",   "icon": "medal",   "rule": "lessons_completed",   "threshold": 1},
    {"code": "lessons_10",  "label": "۱۰ درس کامل",       "icon": "book",    "rule": "lessons_completed",   "threshold": 10},
    {"code": "correct_50",  "label": "۵۰ پاسخ درست",      "icon": "correct", "rule": "correct_answers",     "threshold": 50},
    {"code": "xp_500",      "label": "۵۰۰ XP",            "icon": "bolt",    "rule": "total_xp",            "threshold": 500},
    {"code": "accuracy_95", "label": "دقت ۹۵٪",           "icon": "chart",   "rule": "quiz_accuracy",       "threshold": 95},
    {"code": "focus_10",    "label": "۱۰ جلسه تمرکز",     "icon": "focus",   "rule": "focus_sessions",      "threshold": 10},
]

TOTAL_BADGES = len(BADGE_CATALOGUE)

# `quiz_accuracy` is only meaningful once the learner has answered enough
# questions — without this a single correct answer would read as 100%.
ACCURACY_BADGE_MIN_QUESTIONS = 20


def evaluate_badges(stats: dict) -> set:
    """Return the set of badge codes earned by a learner with these stats.

    `stats` keys mirror the `rule` values in BADGE_CATALOGUE. A missing key
    counts as 0, so a partial stats dict simply earns fewer badges.
    """
    earned = set()
    for badge in BADGE_CATALOGUE:
        value = stats.get(badge["rule"], 0) or 0
        if badge["rule"] == "quiz_accuracy" and \
                stats.get("quiz_questions", 0) < ACCURACY_BADGE_MIN_QUESTIONS:
            continue
        if value >= badge["threshold"]:
            earned.add(badge["code"])
    return earned
