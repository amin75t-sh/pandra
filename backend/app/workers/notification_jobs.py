#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Delayed push for a generation nobody opened.

RQ imports this module by dotted path in the worker process, so the job takes
only the notification id: everything else is read from the row the API wrote.
The row is both the payload and the guard — `read` means the learner already
saw it, and `pushed_at` makes a redelivered timer a no-op.

Scheduled with `Queue.enqueue_in`, which needs the worker's scheduler:
`rq worker --with-scheduler` (see docker-compose.yml). The Redis instance runs
with appendonly, so pending timers survive a restart.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from backend.app.database import SessionLocal
# Notification.owner and Device both carry FKs to users.id; the worker is a
# separate entry point that never calls init_db(), so register the auth models
# before any mapper is configured (same reason adaptive_jobs imports it).
import backend.app.models.auth  # noqa: F401
from backend.app.models.notification import Notification
from backend.app.services.push.push_service import PushService

log = logging.getLogger("notification_jobs")

# The row's own title is the sentence ("درس «...» آماده شد."), so the push
# header says what kind of news this is and the body carries that sentence.
_PUSH_TITLE = "آماده شد"


def _path_for(note: Notification) -> str:
    """The in-app path the push opens when tapped. Unknown shapes land on the
    notifications list rather than nowhere."""
    payload = note.payload or {}
    roadmap_id = payload.get("roadmap_id")
    node_id = payload.get("node_id")
    if not isinstance(roadmap_id, str):
        return "/notifications"
    if note.type == "lesson_ready" and isinstance(node_id, str):
        return f"/app/roadmap/{roadmap_id}/lesson/{node_id}"
    return f"/app/roadmap/{roadmap_id}"


def deliver_if_unread(notification_id: str) -> None:
    """Fire the push unless the learner got there first. Never raises — a push
    is a nudge, and a failed one must not crash the worker."""
    db = SessionLocal()
    try:
        note = db.get(Notification, notification_id)
        if note is None or note.read or note.pushed_at is not None:
            return
        sent, failed = PushService(db).send_to_user(
            note.user_id, title=_PUSH_TITLE, body=note.title, path=_path_for(note))
        # Stamped even with no device bound: the one-shot timer has run, and
        # this row must never push again if the job is redelivered.
        note.pushed_at = datetime.now(timezone.utc)
        db.commit()
        log.info("notification_push id=%s type=%s sent=%d failed=%d",
                 note.id, note.type, sent, failed)
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("notification_push_failed id=%s", notification_id)
    finally:
        db.close()
