#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Win-back routes.

`/internal/winback/tick` is called by the cron container, not by a learner, and
is protected by a shared secret exactly like the daily-challenge batch endpoint:
an unset token means the endpoint always rejects (fail closed).
"""
import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import forbidden, not_found
from backend.app.models.marketing import MarketingEvent, MarketingSend
from backend.app.services.marketing.winback_service import WinbackService

log = logging.getLogger("winback")


def require_winback_token(
        x_internal_token: Optional[str] = Header(default=None,
                                                  alias="X-Internal-Token")) -> None:
    if (not settings.WINBACK_INTERNAL_TOKEN or x_internal_token is None
            or not hmac.compare_digest(x_internal_token.encode("utf-8"),
                                       settings.WINBACK_INTERNAL_TOKEN.encode("utf-8"))):
        raise forbidden("INVALID_INTERNAL_TOKEN", "Invalid or missing internal token.")


internal_router = APIRouter(
    prefix="/internal/winback", tags=["winback-internal"],
    include_in_schema=False, dependencies=[Depends(require_winback_token)])

router = APIRouter(prefix="/api/app/winback", tags=["winback"])


@router.post("/click/{send_id}", status_code=204)
def report_click(send_id: str, user=Depends(get_current_user),
                 db: Session = Depends(get_db)) -> Response:
    """A learner opened a win-back message (from the tray or the inbox).
    Idempotent: the unique (send, event) makes a double tap one click."""
    send = (db.query(MarketingSend)
            .filter(MarketingSend.id == send_id,
                    MarketingSend.user_id == user.id)
            .one_or_none())
    if send is None:
        raise not_found("SEND_NOT_FOUND", "این پیام پیدا نشد.")
    try:
        with db.begin_nested():
            db.add(MarketingEvent(user_id=user.id, send_id=send.id,
                                  event_name="clicked"))
            db.flush()
    except IntegrityError:
        pass
    db.commit()
    return Response(status_code=204)


@internal_router.post("/tick")
def tick(request: Request, db: Session = Depends(get_db)) -> dict:
    queue = getattr(request.app.state, "notification_queue", None)
    summary = WinbackService(db, queue).tick()
    log.info("winback_tick sends=%s holdout=%s dry_run=%s errors=%s",
             summary.get("sends"), summary.get("holdout"),
             summary.get("dry_run"), summary.get("enqueue_errors"))
    return summary
