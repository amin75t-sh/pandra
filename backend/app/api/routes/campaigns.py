#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Learner-facing campaign endpoints: click tracking, SMS consent and the
one-click opt-out link embedded in marketing SMS."""
import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.api.routes.auth import get_current_user
from backend.app.database import get_db
from backend.app.config import settings
from backend.app.errors import forbidden, not_found
from backend.app.services.marketing import campaign_service
from backend.app.services.marketing import sms_provider as sms

log = logging.getLogger("campaigns")

router = APIRouter(prefix="/api/app", tags=["campaigns"])


class SmsConsentRequest(BaseModel):
    status: bool
    source: Optional[str] = "settings"


@router.post("/campaigns/click/{delivery_id}", status_code=204)
def click(delivery_id: str, user=Depends(get_current_user),
          db: Session = Depends(get_db)) -> Response:
    if not campaign_service.record_click(db, user.id, delivery_id):
        raise not_found("DELIVERY_NOT_FOUND", "این پیام پیدا نشد.")
    return Response(status_code=204)


@router.post("/marketing/sms-consent")
def set_sms_consent(req: SmsConsentRequest, user=Depends(get_current_user),
                    db: Session = Depends(get_db)) -> dict:
    row = campaign_service.set_sms_consent(
        db, user.id, req.status, source=(req.source or "settings")[:40])
    return {"status": bool(row.status), "updated": True}


@router.get("/marketing/sms-consent")
def get_sms_consent(user=Depends(get_current_user),
                    db: Session = Depends(get_db)) -> dict:
    from backend.app.models.campaigns import SmsConsent
    row = db.get(SmsConsent, user.id)
    return {"status": bool(row and row.status),
            "consented_at": row.consented_at.isoformat() if row and row.consented_at else None,
            "revoked_at": row.revoked_at.isoformat() if row and row.revoked_at else None}


@router.get("/marketing/sms-opt-out")
def sms_opt_out(token: str = Query(default=""), db: Session = Depends(get_db)):
    """The `{لغو}` link: independent one-click opt-out, no login required."""
    user_id = campaign_service.sms_opt_out(db, token)
    if not user_id:
        return PlainTextResponse("لینک لغو نامعتبر است.", status_code=403)
    return PlainTextResponse("دریافت پیامک‌های بازاریابی برای شما لغو شد.", status_code=200)


def require_campaign_token(
        x_internal_token: Optional[str] = Header(default=None,
                                                  alias="X-Internal-Token")) -> None:
    token = settings.CAMPAIGN_INTERNAL_TOKEN or settings.WINBACK_INTERNAL_TOKEN
    if (not token or x_internal_token is None
            or not hmac.compare_digest(x_internal_token.encode("utf-8"),
                                       token.encode("utf-8"))):
        raise forbidden("INVALID_INTERNAL_TOKEN", "Invalid or missing internal token.")


internal_router = APIRouter(
    prefix="/internal/campaigns", tags=["campaigns-internal"],
    include_in_schema=False, dependencies=[Depends(require_campaign_token)])


@internal_router.post("/tick")
def tick(request: Request, db: Session = Depends(get_db)) -> dict:
    queue = getattr(request.app.state, "notification_queue", None)
    summary = campaign_service.tick(db, queue=queue)
    log.info("campaign_tick scheduled=%s goals=%s exits=%s",
             summary.get("scheduled"), summary.get("goals"), summary.get("exits"))
    return summary
