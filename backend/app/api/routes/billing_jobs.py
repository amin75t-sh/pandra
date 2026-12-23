#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Internal cron endpoints for periodic billing policy jobs."""
import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import forbidden
from backend.app.services.billing.free_credit_policy import run_resumable_monthly_batch

log = logging.getLogger("billing")

internal_router = APIRouter(prefix="/internal/free-credit", tags=["billing-internal"],
                            include_in_schema=False)


def require_billing_job_token(
        x_internal_token: Optional[str] = Header(default=None,
                                                  alias="X-Internal-Token")) -> None:
    token = settings.FREE_CREDIT_INTERNAL_TOKEN or ""
    if not token or x_internal_token is None or not hmac.compare_digest(
            x_internal_token.encode("utf-8"), token.encode("utf-8")):
        raise forbidden("INVALID_INTERNAL_TOKEN", "Invalid or missing internal token.")


@internal_router.post("/monthly-batch", dependencies=[Depends(require_billing_job_token)])
def monthly_batch(db: Session = Depends(get_db)) -> dict:
    result = run_resumable_monthly_batch(db)
    log.info("free_credit_batch processed=%s grants=%s errors=%s",
             result.get("processed"), result.get("monthly_grants"), result.get("errors"))
    return result
