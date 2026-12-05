#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Level & XP awarding service — the authoritative source of truth (spec §10).

The client never submits an XP amount or a correctness claim: this service reads
the XP for an event type from server config, enforces idempotency and the daily
cap, updates the streak, and derives the level. The whole award runs in one
transaction with a row lock on the learner's progress row so concurrent requests
cannot each grant up to the cap.
"""
from datetime import datetime, timezone, timedelta, date
from typing import Optional, Dict, Any, Tuple
from zoneinfo import ZoneInfo

from backend.app.config import settings
from backend.app.errors import bad_request
from backend.app.models.progress import XpEvent
import backend.app.models.referral  # noqa: F401  table the referral hook reads
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.marketing.activity import touch_last_learning
from backend.app import xp_config


class ProgressService:
    def __init__(self, repo: ProgressRepository,
                 daily_cap: Optional[int] = None, tz_name: Optional[str] = None):
        self.repo = repo
        self.daily_cap = settings.XP_DAILY_CAP if daily_cap is None else daily_cap
        self.tz = ZoneInfo(tz_name or settings.XP_TIMEZONE)

    # ---- local-day helpers --------------------------------------------------
    def _now_utc(self) -> datetime:
        return datetime.now(timezone.utc)

    def _local_date(self, now_utc: datetime) -> date:
        return now_utc.astimezone(self.tz).date()

    def _local_day_bounds_utc(self, now_utc: datetime) -> Tuple[datetime, datetime]:
        """The [start, end) of the learner's local calendar day, expressed as NAIVE
        UTC datetimes so they compare cleanly against the stored (naive-UTC)
        created_at on both SQLite and PostgreSQL."""
        local_midnight = datetime.combine(
            now_utc.astimezone(self.tz).date(), datetime.min.time(), tzinfo=self.tz)
        start = local_midnight.astimezone(timezone.utc).replace(tzinfo=None)
        end = (local_midnight + timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)
        return start, end

    # ---- progress snapshot (GET /api/progress) ------------------------------
    def get_progress(self, user_id: str) -> Dict[str, Any]:
        prog = self.repo.get_or_create_progress(user_id)
        now = self._now_utc()
        start, end = self._local_day_bounds_utc(now)
        daily = self.repo.sum_awarded_between(user_id, start, end)
        self.repo.commit()
        return self._progress_payload(prog.total_xp, prog.current_level,
                                      prog.current_streak_days, prog.longest_streak_days,
                                      daily)

    def _progress_payload(self, total_xp, level, streak, longest, daily) -> Dict[str, Any]:
        return {
            "totalXp": total_xp,
            "currentLevel": level,
            "levelTitle": xp_config.level_title(level),
            "levelMinXp": xp_config.level_min_xp(level),
            "nextLevelMinXp": xp_config.next_level_min_xp(level),
            "xpToNextLevel": xp_config.xp_to_next_level(total_xp),
            "currentStreakDays": streak,
            "longestStreakDays": longest,
            "dailyXpEarned": daily,
            "dailyXpCap": self.daily_cap,
        }
    # ---- award (server-side only) -------------------------------------------
    # ---- award (server-side only; no public route) -------------------------------
    def award(self, user_id: str, *, event_type: str, idempotency_key: str,
              lesson_id: Optional[str] = None, attempt_id: Optional[str] = None,
              source_entity_type: Optional[str] = None,
              source_entity_id: Optional[str] = None,
              metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        requested = xp_config.xp_for_event(event_type)
        if requested is None:
            raise bad_request(f"unknown xp event type: {event_type}",
                              {"code": "UNKNOWN_EVENT_TYPE"})

        # 1. Idempotency: a replayed action returns its original award, adds no XP.
        existing = self.repo.get_event_by_idempotency(user_id, idempotency_key)
        if existing is not None:
            prog = self.repo.get_or_create_progress(user_id)
            now = self._now_utc()
            start, end = self._local_day_bounds_utc(now)
            daily = self.repo.sum_awarded_between(user_id, start, end)
            return self._event_payload(existing, prog.total_xp, prog.current_level,
                                       leveled_up=False, daily=daily)

        now = self._now_utc()
        today = self._local_date(now)
        start, end = self._local_day_bounds_utc(now)
        touch_last_learning(self.repo.db, user_id, now.replace(tzinfo=None))

        # 2. Lock the progress row for the whole award (cap safety under concurrency).
        prog = self.repo.get_or_create_progress(user_id, for_update=True)
        prev_level = prog.current_level

        # 3. Daily cap: grant up to the remaining allowance, flag partial/blocked.
        daily_before = self.repo.sum_awarded_between(user_id, start, end)
        remaining = max(0, self.daily_cap - daily_before)
        awarded = min(requested, remaining)
        cap_applied = awarded < requested

        # 4. Streak: any qualifying learning action advances the streak once per
        # local day (a same-day repeat leaves it unchanged; a one-day gap continues
        # it; a longer gap resets to 1). The activity counts even when the cap
        # zeroes the XP.
        self._advance_streak(prog, today)

        # 5. Ledger row (records the full requested + actual awarded + cap flag).
        event = XpEvent(
            user_id=user_id, event_type=event_type,
            requested_xp=requested, awarded_xp=awarded,
            source_entity_type=source_entity_type, source_entity_id=source_entity_id,
            lesson_id=lesson_id, attempt_id=attempt_id,
            idempotency_key=idempotency_key, event_metadata=metadata or {},
            cap_applied=cap_applied)
        self.repo.add_event(event)

        # 6. Cumulative XP + derived level.
        prog.total_xp += awarded
        prog.current_level = xp_config.level_for_xp(prog.total_xp)
        leveled_up = prog.current_level > prev_level

        # 7. Referral activation (level 2), in this same transaction. Local
        # import: referral_service pulls in auth and billing, which must stay
        # free to import this module without a cycle.
        from backend.app.services.referral_service import ReferralService
        ReferralService(self.repo.db).on_level_reached(
            user_id, prev_level, prog.current_level)

        self.repo.commit()
        return self._event_payload(event, prog.total_xp, prog.current_level,
                                   leveled_up=leveled_up, daily=daily_before + awarded)

    def record_activity(self, user_id: str) -> None:
        """A day of learning that earns no XP (a question to the tutor): it
        keeps the daily streak alive, nothing else. Idempotent within a day."""
        prog = self.repo.get_or_create_progress(user_id, for_update=True)
        self._advance_streak(prog, self._local_date(self._now_utc()))
        touch_last_learning(self.repo.db, user_id)
        self.repo.commit()

    def _advance_streak(self, prog, today: date) -> None:
        last = prog.last_qualifying_activity_date
        if last == today:
            return                        # already counted today
        if last == today - timedelta(days=1):
            prog.current_streak_days += 1  # consecutive day
        else:
            prog.current_streak_days = 1   # first day or streak broken
        prog.last_qualifying_activity_date = today
        prog.longest_streak_days = max(prog.longest_streak_days, prog.current_streak_days)

    def _event_payload(self, event: XpEvent, total_xp: int, level: int,
                       *, leveled_up: bool, daily: int) -> Dict[str, Any]:
        return {
            "eventId": event.id,
            "awardedXp": event.awarded_xp,
            "capApplied": event.cap_applied,
            "totalXp": total_xp,
            "currentLevel": level,
            "levelMinXp": xp_config.level_min_xp(level),
            "nextLevelMinXp": xp_config.next_level_min_xp(level),
            "xpToNextLevel": xp_config.xp_to_next_level(total_xp),
            "leveledUp": leveled_up,
            "dailyXpEarned": daily,
            "dailyXpCap": self.daily_cap,
        }

    # ---- event history (GET /api/progress/events) ---------------------------
    def list_events(self, user_id: str, limit: int = 20) -> list:
        rows = self.repo.list_events(user_id, limit=limit)
        return [{
            "eventId": e.id,
            "eventType": e.event_type,
            "awardedXp": e.awarded_xp,
            "capApplied": e.cap_applied,
            "createdAt": e.created_at,
        } for e in rows]
