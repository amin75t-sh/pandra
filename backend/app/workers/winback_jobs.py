#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RQ delivery for one planned win-back message.

The planner may sit hours ahead of the send window, so delivery re-checks the
world: the flow may have been switched off, the send may already have happened
(a duplicate job), and the learner may have come back since the tick. Only then
does it write the inbox row (always), push (best-effort), and record the
outcome on the send row.
"""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.app.database import SessionLocal
from backend.app.models.account import UserSettings
from backend.app.models.auth import User
from backend.app.models.billing import CreditLedgerEntry
from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
from backend.app.models.notification import Notification
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.push.push_service import PushService

log = logging.getLogger("winback")

# RQ imports this dotted path in the worker process. Same string the planner
# passes to enqueue_in; keep them in lockstep.
WORKER_PATH = "backend.app.workers.winback_jobs.deliver_send"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _with_click(path: str, send_id: str) -> str:
    separator = "&" if "?" in path else "?"
    return f"{path}{separator}wb={send_id}"


def _skip(db: Session, send: MarketingSend, reason: str) -> None:
    send.status = "skipped"
    send.error = reason
    db.commit()
    log.info("winback: send %s skipped (%s)", send.id, reason)


def _opted_out(db: Session, user_id: str) -> bool:
    row = db.get(UserSettings, user_id)
    return row is not None and row.smart_reminders is False


GRANT_TTL_DAYS = 7
GRANT_CAP_DAYS = 90


def _grant_if_configured(db: Session, send: MarketingSend, step: MarketingStep,
                         now: datetime) -> bool:
    """Deposit the step's bamboo, at most once per user per 90 days."""
    if not step.grant_credits or step.grant_credits <= 0:
        return False
    prefix = f"winback:{send.user_id}:"
    recent = (db.query(CreditLedgerEntry.id)
              .filter(CreditLedgerEntry.user_id == send.user_id,
                      CreditLedgerEntry.kind == "grant",
                      CreditLedgerEntry.ref.like(f"{prefix}%"),
                      CreditLedgerEntry.created_at >= now - timedelta(days=GRANT_CAP_DAYS))
              .first())
    if recent is not None:
        return False
    granted = CreditService(db).add_granted_lot(
        send.user_id, "grant", step.grant_credits,
        f"{prefix}{step.id}", expires_at=now + timedelta(days=GRANT_TTL_DAYS))
    if granted:
        db.commit()
    return granted


def deliver_send(send_id: str) -> None:
    """RQ entrypoint: serializable argument only (the send id)."""
    db = SessionLocal()
    try:
        send = db.get(MarketingSend, send_id)
        if send is None or send.status != "queued":
            return
        flow = db.get(MarketingFlow, send.flow_id)
        step = db.get(MarketingStep, send.step_id)
        user = db.get(User, send.user_id)
        if flow is None or step is None or user is None:
            _skip(db, send, "missing flow, step or user")
            return
        if flow.mode != "live":
            _skip(db, send, "flow is not live")
            return
        if _opted_out(db, send.user_id):
            _skip(db, send, "marketing opt-out")
            return
        if (user.last_learning_at is not None and send.created_at is not None
                and user.last_learning_at > send.created_at):
            _skip(db, send, "learner returned after planning")
            return

        note = Notification(
            user_id=send.user_id, type="winback", title=step.inbox_title,
            payload={"body": step.inbox_body, "path": step.path,
                     "send_id": send.id, "flow": flow.key})
        db.add(note)
        db.commit()
        db.refresh(note)

        try:
            PushService(db).send_to_user(
                send.user_id, title=step.push_title, body=step.push_body,
                path=_with_click(step.path, send.id))
        except Exception:  # noqa: BLE001 - the inbox row already exists
            log.exception("winback: push failed for send %s", send.id)

        now = _now()
        try:
            _grant_if_configured(db, send, step, now)
        except Exception:  # noqa: BLE001 - the message is already out
            log.exception("winback: grant failed for send %s", send.id)

        send.status = "sent"
        send.notification_id = note.id
        send.sent_at = now
        db.commit()
    except Exception as exc:  # noqa: BLE001 - record it, then let RQ see it
        send = db.get(MarketingSend, send_id)
        if send is not None and send.status == "queued":
            send.status = "failed"
            send.error = str(exc)[:1000]
            db.commit()
        raise
    finally:
        db.close()
