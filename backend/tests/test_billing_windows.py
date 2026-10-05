#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quota windows.

Every assertion here exists because the obvious implementation is wrong: the
project stores naive UTC, so a UTC-derived day would reset a learner's quota at
03:30 Tehran, and a Gregorian month would not match the month a Persian-speaking
student thinks in.
"""
from datetime import date, datetime, timezone

from backend.app.services.billing import windows
from backend.app.services.billing.features import FEATURE_KEYS, FEATURE_LABELS_FA


def test_registry_is_exactly_the_known_keys():
    assert FEATURE_KEYS == frozenset({
        "tutor.message", "tutor.image_read", "roadmap.generate",
        "roadmap.node", "adaptive.generate", "daily_challenge",
        "final_exam.open"})


def test_every_key_has_a_persian_label():
    assert set(FEATURE_LABELS_FA) == set(FEATURE_KEYS)
    assert all(v.strip() for v in FEATURE_LABELS_FA.values())


def test_tehran_day_rolls_over_at_tehran_midnight_not_utc():
    """20:29 UTC is still 2026-09-22 in Tehran (+03:30); 20:30 UTC is the 23rd."""
    before = datetime(2026, 9, 22, 20, 29, tzinfo=timezone.utc)
    after = datetime(2026, 9, 22, 20, 30, tzinfo=timezone.utc)
    assert windows.tehran_today(before) == date(2026, 9, 22)
    assert windows.tehran_today(after) == date(2026, 9, 23)


def test_naive_input_is_treated_as_utc():
    """Model timestamps are naive UTC, so callers will pass naive datetimes."""
    naive = datetime(2026, 9, 22, 20, 30)
    assert windows.tehran_today(naive) == date(2026, 9, 23)


def test_jalali_month_bounds_for_a_31_day_month():
    """1405-07-01 (مهر) is 2026-09-23; مهر has 30 days, ending 2026-10-22."""
    start, end = windows.jalali_month_bounds(date(2026, 10, 1))
    assert start == date(2026, 9, 23)
    assert end == date(2026, 10, 22)


def test_jalali_month_bounds_are_inclusive_and_contain_the_day():
    for d in (date(2026, 9, 23), date(2026, 10, 22), date(2026, 10, 5)):
        start, end = windows.jalali_month_bounds(d)
        assert start <= d <= end


def test_a_day_just_before_a_jalali_month_start_lands_in_the_previous_month():
    start, end = windows.jalali_month_bounds(date(2026, 9, 22))
    assert end == date(2026, 9, 22)
    assert start < date(2026, 9, 22)


def test_next_daily_reset_is_the_next_tehran_midnight_in_naive_utc():
    now = datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc)   # 15:30 Tehran
    reset = windows.next_daily_reset(now)
    assert reset.tzinfo is None
    assert reset == datetime(2026, 9, 22, 20, 30)


def test_next_monthly_reset_is_the_day_after_the_jalali_month_ends():
    now = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)
    reset = windows.next_monthly_reset(now)
    # مهر ends 2026-10-22 Tehran, so the window reopens at Tehran midnight
    # starting 2026-10-23 — which is 2026-10-22 20:30 UTC.
    assert reset == datetime(2026, 10, 22, 20, 30)


def test_jalali_month_bounds_cross_the_year_at_esfand():
    """`used()` sums a Jalali month, so a wrong year-wraparound at Esfand would
    silently mis-bill every learner once a year. Esfand 1404 (the `j.month ==
    12` branch) must land on 1405-01-01, not overflow within 1404."""
    start, end = windows.jalali_month_bounds(date(2026, 3, 1))
    assert (start, end) == (date(2026, 2, 20), date(2026, 3, 20))
    # the very next day must start its own month, contiguous with no gap or
    # overlap
    next_start, next_end = windows.jalali_month_bounds(date(2026, 3, 21))
    assert next_start == date(2026, 3, 21)
    assert next_end == date(2026, 4, 20)
