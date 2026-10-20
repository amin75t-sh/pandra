#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quota windows, in the learner's calendar rather than the database's.

Two conversions live here and nowhere else:

*Tehran day.* Models store naive UTC. Deriving the counter's day from that would
roll the window over at 03:30 local, so a learner who studies late would find
their quota reset mid-session and their morning quota already spent. The zone
comes from `settings.XP_TIMEZONE`, the same knob `progress_service` and
`daily_challenge_service` already use for the XP day and the streak.

*Jalali month.* The monthly cap is a SUM over the rows of one Persian calendar
month, because that is the month a student here means by "این ماه". Only the
bounds are computed; nothing is stored in Jalali.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import jdatetime

from backend.app.config import settings


def _tz() -> ZoneInfo:
    # Read per call rather than at import: tests flip settings at runtime.
    return ZoneInfo(settings.XP_TIMEZONE)


def _aware(now: Optional[datetime]) -> datetime:
    """Normalise to an aware UTC datetime. A naive value is UTC, matching how
    every model in this project stores timestamps."""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now


def tehran_today(now: Optional[datetime] = None) -> date:
    """The local calendar day a usage counter is keyed on."""
    return _aware(now).astimezone(_tz()).date()


def jalali_year_month(day: date) -> tuple[int, int]:
    """Jalali (year, month) containing `day`."""
    j = jdatetime.date.fromgregorian(date=day)
    return j.year, j.month


def jalali_month_bounds(day: date) -> tuple[date, date]:
    """First and last Gregorian day of the Jalali month containing `day`.

    Both ends are inclusive, so a caller can filter with `start <= day <= end`.
    """
    j = jdatetime.date.fromgregorian(date=day)
    start = jdatetime.date(j.year, j.month, 1).togregorian()
    if j.month == 12:
        next_start = jdatetime.date(j.year + 1, 1, 1)
    else:
        next_start = jdatetime.date(j.year, j.month + 1, 1)
    end = next_start.togregorian() - timedelta(days=1)
    return start, end


def _local_midnight_utc(day: date) -> datetime:
    """Naive-UTC instant at which `day` begins in the local zone."""
    local = datetime.combine(day, datetime.min.time(), tzinfo=_tz())
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def next_daily_reset(now: Optional[datetime] = None) -> datetime:
    """When the daily window reopens, as naive UTC (what the API serialises)."""
    return _local_midnight_utc(tehran_today(now) + timedelta(days=1))


def next_monthly_reset(now: Optional[datetime] = None) -> datetime:
    """When the monthly window reopens, as naive UTC."""
    _, end = jalali_month_bounds(tehran_today(now))
    return _local_midnight_utc(end + timedelta(days=1))
