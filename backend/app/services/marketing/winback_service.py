#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The daily planner.

One tick decides, per eligible learner, which single message they get today:
priority order across flows, the next unsent step within a flow, the global
frequency cap, holdout, rollout, and the 17:00–21:00 Tehran send window. Rows
are written and (for live flows) one delayed RQ job is enqueued per send.
Delivery itself is `workers/winback_jobs.py`, which re-checks the learner right
before sending.
"""
import hashlib
import logging
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.final_exam import FinalExamAttempt
from backend.app.models.marketing import MarketingEvent, MarketingFlow, MarketingSend, MarketingStep
from backend.app.models.tutor import TutorSession
import backend.app.models.tutor_attachment  # noqa: F401  TutorMessage -> TutorAttachment
from backend.app.services.marketing.segments import eligible_user_ids

log = logging.getLogger("winback")

# The RQ entrypoint. Deliberately the same dotted path Task 6's module exposes.
WORKER_PATH = "backend.app.workers.winback_jobs.deliver_send"

FREQUENCY_SPACING = timedelta(days=3)
FREQUENCY_WINDOW = timedelta(days=30)
FREQUENCY_MAX = 3


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _bucket(user_id: str, flow_key: str, salt: str) -> int:
    """Stable 0–99 bucket: the same user always lands in the same slice."""
    digest = hashlib.sha256(f"{salt}:{flow_key}:{user_id}".encode("utf-8")).hexdigest()
    return int(digest, 16) % 100


class WinbackService:
    def __init__(self, db: Session, queue=None):
        self.db = db
        self.queue = queue
        self.tz = ZoneInfo(settings.XP_TIMEZONE)

    # ---- scheduling ---------------------------------------------------------
    def _scheduled_for(self, user_id: str, now: datetime) -> datetime:
        """A naive-UTC instant inside 17:00–21:00 Tehran, spread per user.

        A tick that runs after 21:00 Tehran targets tomorrow's window instead
        of sending immediately, so a late catch-up never lands at midnight.
        """
        local = now.replace(tzinfo=timezone.utc).astimezone(self.tz)
        day = local.date()
        end_today = datetime.combine(day, time(21, 0), tzinfo=self.tz)
        # Too late to start today (the last minute is reserved for the sweep),
        # and never on Friday: the weekend rule is about the send day, not the
        # tick day, so a Thursday-night tick rolls all the way to Saturday.
        if local >= end_today - timedelta(minutes=1) or day.weekday() == 4:
            day += timedelta(days=1)
        while day.weekday() == 4:
            day += timedelta(days=1)
        start = datetime.combine(day, time(17, 0), tzinfo=self.tz)
        candidate = start + timedelta(seconds=_bucket(user_id, str(day), "schedule") * 144)
        if candidate <= local:  # catch-up inside today's remaining window
            catch_up = local + timedelta(minutes=1)
            if catch_up >= datetime.combine(local.date(), time(21, 0), tzinfo=self.tz):
                next_day = local.date() + timedelta(days=1)
                while next_day.weekday() == 4:
                    next_day += timedelta(days=1)
                candidate = (datetime.combine(next_day, time(17, 0), tzinfo=self.tz)
                             + (candidate - start))
            else:
                candidate = catch_up
        return candidate.astimezone(timezone.utc).replace(tzinfo=None)

    # ---- caps ---------------------------------------------------------------
    def _load_history(self, now: datetime) -> None:
        """One query for every send in the cap window, keyed by user.

        The tick must not run one SELECT per candidate: the eligible set is the
        learner base. Rows recorded during this tick are appended in memory.
        """
        self._history: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
        rows = (self.db.query(MarketingSend.user_id, MarketingSend.status,
                              MarketingSend.sent_at, MarketingSend.created_at)
                .filter(MarketingSend.created_at >= now - FREQUENCY_WINDOW,
                        MarketingSend.status != "skipped")
                .all())
        for user_id, status, sent_at, created_at in rows:
            self._history[user_id].append((sent_at or created_at, status))
        try:
            from sqlalchemy import inspect as sa_inspect
            from backend.app.models.campaigns import CampaignDelivery
            if self.db.get_bind().dialect.has_table(self.db.connection(), "campaign_deliveries"):
                rows = (self.db.query(CampaignDelivery.user_id, CampaignDelivery.status,
                                      CampaignDelivery.sent_at, CampaignDelivery.created_at)
                        .filter(CampaignDelivery.created_at >= now - FREQUENCY_WINDOW,
                                CampaignDelivery.status.in_(("queued", "sending", "sent")))
                        .all())
                for user_id, status, sent_at, created_at in rows:
                    norm = "sent" if status == "sent" else "queued"
                    self._history[user_id].append((sent_at or created_at, norm))
        except Exception:  # noqa: BLE001
            log.exception("winback: could not read campaign frequency history")

    def _recently_messaged(self, user_id: str, now: datetime) -> bool:
        recent_cut = now - FREQUENCY_SPACING
        window_cut = now - FREQUENCY_WINDOW
        in_window = 0
        for moment, status in self._history.get(user_id, ()):
            if moment is None or status == "failed":
                # A failed delivery never reached the learner, so it must not
                # hold the next step back for three days.
                continue
            if moment >= recent_cut:
                return True
            # Control/dry-run rows pace the sequence but are not messages, so
            # they must not consume the 3-per-30-days message cap.
            if status in ("queued", "sent") and moment >= window_cut:
                in_window += 1
        return in_window >= FREQUENCY_MAX

    # ---- writing ------------------------------------------------------------
    def _record(self, flow: MarketingFlow, step: MarketingStep, user_id: str,
                status: str, scheduled_for: Optional[datetime],
                now: datetime) -> Optional[MarketingSend]:
        send = MarketingSend(
            user_id=user_id, flow_id=flow.id, step_id=step.id,
            step_index=step.step_index, status=status,
            scheduled_for=scheduled_for, created_at=now)
        try:
            with self.db.begin_nested():
                self.db.add(send)
                self.db.flush()
        except IntegrityError:
            return None
        self._history.setdefault(user_id, []).append((now, status))
        return send

    def _enqueue(self, send: MarketingSend, now: datetime, summary: dict) -> None:
        if self.queue is None:
            summary["enqueue_errors"] += 1
            return
        delay = max(timedelta(0), (send.scheduled_for or now) - now)
        try:
            self.queue.enqueue_in(delay, WORKER_PATH, send.id, job_timeout=60,
                                  job_id=f"winback-{send.id}")
        except Exception:  # noqa: BLE001 - a broker outage must not lose the plan
            log.exception("winback: enqueue failed for send %s", send.id)
            summary["enqueue_errors"] += 1

    def _requeue_overdue(self, now: datetime, summary: dict) -> None:
        # A job that claimed the row and then crashed never committed anything
        # (claim, notification and sent-mark share the row's lifecycle), so a
        # stale `sending` row is safe to plan again.
        stale = (self.db.query(MarketingSend)
                 .filter(MarketingSend.status == "sending",
                         MarketingSend.sent_at.is_(None),
                         MarketingSend.created_at <= now - timedelta(minutes=15))
                 .all())
        for send in stale:
            send.status = "queued"
        overdue = (self.db.query(MarketingSend)
                   .filter(MarketingSend.status == "queued",
                           MarketingSend.scheduled_for.isnot(None),
                           MarketingSend.scheduled_for <= now)
                   .all())
        for send in overdue:
            target = self._scheduled_for(send.user_id, now)
            if send.scheduled_for is None or send.scheduled_for < target:
                send.scheduled_for = target
            self._enqueue(send, now, summary)

    # ---- the tick -----------------------------------------------------------
    def tick(self, now: Optional[datetime] = None) -> dict:
        now = now or _now()
        summary = {"flows": {}, "sends": 0, "holdout": 0, "dry_run": 0,
                   "enqueue_errors": 0, "paused": 0}
        local = now.replace(tzinfo=timezone.utc).astimezone(self.tz)
        # Requeue even on Friday: `_scheduled_for` re-targets to Saturday, so
        # a missed send is not lost just because its retry day is the weekend.
        self._requeue_overdue(now, summary)
        if local.weekday() == 4:  # no new marketing messages on Friday
            self.db.commit()
            return summary
        self._load_history(now)
        chosen: set[str] = set()
        flows = (self.db.query(MarketingFlow)
                 .order_by(MarketingFlow.priority, MarketingFlow.key).all())

        for flow in flows:
            if flow.mode == "live" and _auto_pause(self.db, flow, now):
                summary["paused"] += 1
                continue
            if flow.mode not in ("dry_run", "live"):
                continue
            steps = (self.db.query(MarketingStep)
                     .filter_by(flow_id=flow.id)
                     .order_by(MarketingStep.step_index).all())
            if not steps:
                continue

            handled: dict[str, set[int]] = defaultdict(set)
            for user_id, step_index in (self.db.query(
                    MarketingSend.user_id, MarketingSend.step_index)
                    .filter_by(flow_id=flow.id).all()):
                handled[user_id].add(step_index)

            flow_summary = {"eligible": 0, "created": 0}
            for step in steps:
                for user_id in eligible_user_ids(
                        self.db, flow.key, step.step_index, step.delay_days, now):
                    flow_summary["eligible"] += 1
                    if user_id in chosen:
                        continue
                    next_index = next(
                        (s.step_index for s in steps
                         if s.step_index not in handled.get(user_id, set())), None)
                    if next_index != step.step_index:
                        continue
                    if self._recently_messaged(user_id, now):
                        continue

                    if _bucket(user_id, flow.key, "holdout") < flow.holdout_percent:
                        if self._record(flow, step, user_id, "holdout", None, now) is not None:
                            chosen.add(user_id)
                            summary["holdout"] += 1
                            flow_summary["created"] += 1
                        continue

                    if _bucket(user_id, flow.key, "rollout") >= flow.rollout_percent:
                        continue

                    if flow.mode == "dry_run":
                        if self._record(flow, step, user_id, "dry_run", None, now) is not None:
                            chosen.add(user_id)
                            summary["dry_run"] += 1
                            flow_summary["created"] += 1
                        continue

                    send = self._record(flow, step, user_id, "queued",
                                        self._scheduled_for(user_id, now), now)
                    if send is None:
                        continue
                    chosen.add(user_id)
                    summary["sends"] += 1
                    flow_summary["created"] += 1
                    self._enqueue(send, now, summary)

            summary["flows"][flow.key] = flow_summary

        self.db.commit()
        return summary


# ---- reporting --------------------------------------------------------------
RETURN_WINDOW = timedelta(days=7)


def _empty_stats() -> dict:
    return {"sent": 0, "holdout": 0, "returned_sent": 0, "returned_holdout": 0,
            "clicks": 0, "grant_credits": 0, "uplift": 0.0, "cost_per_return": None}


def report(db: Session, days: int = 30, since: Optional[datetime] = None) -> dict:
    """Per-flow delivery and return counts over a window.

    "Returned" needs a learning event (tutor session or exam attempt) inside
    seven days of the send — the same definition the spec pins. Control rows
    use their assignment time as the window start, so sent and holdout are
    compared on the same clock.
    """
    now = _now()
    start = since or (now - timedelta(days=days))
    flows = (db.query(MarketingFlow)
             .order_by(MarketingFlow.priority, MarketingFlow.key).all())
    stats = {flow.key: _empty_stats() for flow in flows}
    flow_key = {flow.id: flow.key for flow in flows}
    steps = {step.id: step for step in db.query(MarketingStep).all()}

    sends = (db.query(MarketingSend)
             .filter(MarketingSend.created_at >= start,
                     MarketingSend.status.in_(("sent", "holdout")))
             .all())
    send_ids = [send.id for send in sends]
    clicks = dict(db.query(MarketingEvent.send_id, func.count())
                  .filter(MarketingEvent.event_name == "clicked",
                          MarketingEvent.send_id.in_(send_ids))
                  .group_by(MarketingEvent.send_id).all()) if send_ids else {}

    # Only learners who received something in the window matter here, so the
    # activity scan is bounded by campaign reach rather than the whole base.
    recipients = {send.user_id for send in sends}
    earliest = min((send.sent_at or send.created_at) for send in sends) if sends else start
    events: dict[str, list[datetime]] = defaultdict(list)
    if recipients:
        for user_id, stamp in (db.query(TutorSession.user_id, TutorSession.created_at)
                               .filter(TutorSession.user_id.in_(recipients),
                                       TutorSession.created_at >= earliest).all()):
            events[user_id].append(stamp)
        for user_id, stamp in (db.query(FinalExamAttempt.user_id,
                                        FinalExamAttempt.started_at)
                               .filter(FinalExamAttempt.user_id.in_(recipients),
                                       FinalExamAttempt.started_at >= earliest).all()):
            events[user_id].append(stamp)
    for stamps in events.values():
        stamps.sort()

    # Last-touch attribution: a session is credited to exactly one message —
    # the latest send before it whose 7-day window still covers it. Without
    # this, one session would lift every overlapping flow (and its holdout).
    timeline_by_user: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for send in sends:
        timeline_by_user[send.user_id].append(
            (send.sent_at or send.created_at, send.id))
    credited: set[str] = set()
    for user_id, stamps in events.items():
        timeline = sorted(timeline_by_user.get(user_id, ()))
        if not timeline:
            continue
        moments = [moment for moment, _ in timeline]
        for stamp in stamps:
            index = bisect_right(moments, stamp) - 1
            if index < 0:
                continue
            t0, send_id = timeline[index]
            if stamp <= t0 + RETURN_WINDOW:
                credited.add(send_id)

    for send in sends:
        key = flow_key.get(send.flow_id)
        if key is None:
            continue
        row = stats[key]
        returned = send.id in credited
        if send.status == "sent":
            row["sent"] += 1
            row["returned_sent"] += int(returned)
            row["clicks"] += int(clicks.get(send.id, 0))
            step = steps.get(send.step_id)
            row["grant_credits"] += step.grant_credits if step else 0
        else:
            row["holdout"] += 1
            row["returned_holdout"] += int(returned)

    for row in stats.values():
        sent_rate = row["returned_sent"] / row["sent"] if row["sent"] else 0.0
        hold_rate = (row["returned_holdout"] / row["holdout"]
                     if row["holdout"] else 0.0)
        row["uplift"] = round(sent_rate - hold_rate, 4)
        row["cost_per_return"] = (round(row["grant_credits"] / row["returned_sent"], 1)
                                  if row["returned_sent"] else None)

    return {"since": (start.isoformat() if start else None), "flows": stats}


# ---- auto-pause -------------------------------------------------------------
AUTO_PAUSE_AFTER_DAYS = 21
AUTO_PAUSE_MIN_SENDS = 100
MIN_UPLIFT = 0.02
MAX_COST_PER_RETURN_CREDITS = 50


def _auto_pause(db: Session, flow: MarketingFlow, now: datetime) -> bool:
    """Turn a live flow off when its own numbers say it does not work.

    Evaluated inside the tick, never for a young flow or a thin sample: a
    noisy 20-message week must not kill a campaign.
    """
    if flow.mode != "live" or flow.live_since is None:
        return False
    if now - flow.live_since < timedelta(days=AUTO_PAUSE_AFTER_DAYS):
        return False
    stats = report(db, since=flow.live_since)["flows"].get(flow.key)
    if not stats or stats["sent"] < AUTO_PAUSE_MIN_SENDS:
        return False
    weak = stats["uplift"] < MIN_UPLIFT
    costly = (stats["cost_per_return"] is not None
              and stats["cost_per_return"] > MAX_COST_PER_RETURN_CREDITS)
    if not (weak or costly):
        return False
    flow.mode = "off"
    flow.paused_reason = ("توقف خودکار: هزینهٔ هر بازگشت بالاست" if costly
                          else "توقف خودکار: uplift کمتر از ۲ درصد است")
    db.commit()
    log.warning("winback: auto-paused flow %s (%s)", flow.key, flow.paused_reason)
    return True
