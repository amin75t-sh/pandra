#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The in-app notification a finished generation earns, and the one-shot
delayed push that follows it if the learner never opens the thing.

Why a timer instead of a periodic sweep: each notification schedules exactly
one `enqueue_in(10 minutes)`. Redis runs with `appendonly`, so a restart does
not lose a pending timer, and a read notification costs the job one row lookup
instead of a query per interval. The timer is enqueued onto its own queue,
listened to before the generation queue, so a long lesson job cannot delay it.

The push is deliberately best-effort. A broker outage or an unconfigured FCM
must never fail the generation that earned the notification — the in-app row
is already committed by then.
"""
import logging
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.notification import Notification

log = logging.getLogger("notifications")

# Dotted path RQ imports in the worker process. Serializable arguments only:
# the notification id, nothing closed over from the request.
WORKER_PATH = "backend.app.workers.notification_jobs.deliver_if_unread"


def notify_ready(db: Session, rq_queue: Optional[Any], *, user_id: str, kind: str,
                 title: str, payload: Optional[dict] = None) -> Notification:
    """Write the in-app row, then arm the delayed push.

    Committed before the timer is enqueued, so the worker can always read the
    row it is handed — the same ordering `GenerationQueue._dispatch` uses."""
    note = Notification(user_id=user_id, type=kind, title=title, payload=payload or {})
    db.add(note)
    db.commit()
    db.refresh(note)
    schedule_push(rq_queue, note.id)
    return note


def schedule_push(rq_queue: Optional[Any], notification_id: str) -> None:
    delay = settings.NOTIFICATION_PUSH_DELAY_MINUTES
    if rq_queue is None or delay <= 0:
        return
    try:
        rq_queue.enqueue_in(timedelta(minutes=delay), WORKER_PATH, notification_id,
                            job_timeout=60)
    except Exception:  # noqa: BLE001 - a nudge is never worth failing the request
        log.exception("notifications: could not schedule push for %s", notification_id)


def mark_opened(db: Session, user_id: str, *, kind: str, roadmap_id: str,
                node_id: Optional[str] = None) -> int:
    """Mark the notifications pointing at what the learner just opened as read.

    Called from the GETs that render a roadmap or lesson, and from the app's own
    "I displayed it" ping. Filtered by `kind` so opening a roadmap does not mark
    every lesson notification under it read — those were separate promises.
    `user_id` is part of the filter, so another learner's row can never match.
    """
    stmt = select(Notification).where(Notification.user_id == user_id,
                                      Notification.type == kind,
                                      Notification.read.is_(False))
    changed = 0
    for row in db.scalars(stmt).all():
        payload = row.payload or {}
        if payload.get("roadmap_id") != roadmap_id:
            continue
        if node_id is not None and payload.get("node_id") != node_id:
            continue
        row.read = True
        changed += 1
    if changed:
        db.commit()
    return changed
