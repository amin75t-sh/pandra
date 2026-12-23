#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI routes for the Daily Challenge feature (spec:
docs/superpowers/specs/2026-09-17-daily-challenge-design.md).

Two audiences: the learner-facing pair (auth required, gated behind
XP_ENABLE_DAILY_CHALLENGE) and one internal batch endpoint an external cron
calls once a day to generate that day's challenges for every active user —
protected by a shared secret, not user auth."""
import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import forbidden, not_found
from backend.app.api.routes.auth import get_current_user
from backend.app.api.routes.billing_gate import gate
from backend.app.services.billing import features as billing_features
from backend.app.services.daily_challenge_service import DailyChallengeService
from backend.app.services.primary.access import primary_grade_of


def require_high_school_learner(user=Depends(get_current_user)) -> None:
    if primary_grade_of(user) is not None:
        raise not_found("PRIMARY_NOT_SUPPORTED",
                        "چالش روزانه برای پایه‌های دبستان هنوز فعال نیست.")
from backend.app.schemas.daily_challenge import (
    DailyChallengeOut, DailyChallengeAnswerRequest, DailyChallengeAnswerResponse,
    DailyChallengeGenerateResponse)

log = logging.getLogger("daily_challenge")


def require_daily_challenge_enabled() -> None:
    """Same kill-switch pattern as adaptive_learning's gate: a disabled feature
    is indistinguishable from a not-yet-built one."""
    if not settings.XP_ENABLE_DAILY_CHALLENGE:
        raise not_found("DAILY_CHALLENGE_DISABLED", "This feature is not enabled.")


router = APIRouter(
    prefix="/api/daily-challenge", tags=["daily-challenge"],
    dependencies=[Depends(get_current_user), Depends(require_daily_challenge_enabled),
                  Depends(require_high_school_learner)])


@router.get("", response_model=DailyChallengeOut)
def get_today_challenge(db: Session = Depends(get_db),
                        user=Depends(gate(billing_features.DAILY_CHALLENGE))):
    # Check, never charge: the worker pre-generates the challenge, so billing
    # a unit per GET would charge the learner for refreshing the page. There
    # is deliberately no EntitlementService.consume call anywhere here.
    return DailyChallengeService(db).get_today(user.id)


@router.post("/{challenge_id}/answers", response_model=DailyChallengeAnswerResponse)
def answer_daily_challenge(challenge_id: str, req: DailyChallengeAnswerRequest,
                           db: Session = Depends(get_db), user=Depends(get_current_user)):
    return DailyChallengeService(db).submit_answer(
        user.id, challenge_id, position=req.position, selected_index=req.selectedIndex)


# ---- internal batch generation (external cron -> this endpoint) ------------
def require_internal_token(
        x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token")) -> None:
    """No user auth here — the caller is a cron job, not a learner. An unset
    DAILY_CHALLENGE_INTERNAL_TOKEN means the endpoint always rejects, so an
    unconfigured deployment fails closed rather than open."""
    if (not settings.DAILY_CHALLENGE_INTERNAL_TOKEN or x_internal_token is None
            or not hmac.compare_digest(x_internal_token.encode("utf-8"),
                                       settings.DAILY_CHALLENGE_INTERNAL_TOKEN.encode("utf-8"))):
        raise forbidden("INVALID_INTERNAL_TOKEN", "Invalid or missing internal token.")


internal_router = APIRouter(
    prefix="/internal/daily-challenge", tags=["daily-challenge-internal"],
    include_in_schema=False, dependencies=[Depends(require_internal_token)])


@internal_router.post("/generate", response_model=DailyChallengeGenerateResponse)
def generate_daily_challenges(db: Session = Depends(get_db)):
    svc = DailyChallengeService(db)
    if not settings.XP_ENABLE_DAILY_CHALLENGE:
        return {"challengeDate": svc.local_today().isoformat(), "createdCount": 0,
                "alreadyExistedCount": 0, "skippedCount": 0}
    summary = svc.generate_for_all_users(svc.local_today())
    log.info("daily_challenge_generate date=%s created=%s existed=%s skipped=%s",
             summary["challengeDate"], summary["createdCount"],
             summary["alreadyExistedCount"], summary["skippedCount"])
    return summary
