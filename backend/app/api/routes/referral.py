#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for student referrals: /api/referral.

The caller is always the token's user. `GET /api/referral` creates the share
code lazily, so it commits after building the summary.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.schemas.referral import ReferralClaimRequest, ReferralSummary
from backend.app.services.referral_service import ReferralService

router = APIRouter(prefix="/api/referral", tags=["referral"])


@router.get("", response_model=ReferralSummary)
def get_summary(user=Depends(get_current_user), db: Session = Depends(get_db)):
    summary = ReferralService(db).summary(user.id)
    db.commit()  # persists the lazily-created code
    return summary


@router.get("/check")
def check_code(code: str = Query(...), user=Depends(get_current_user),
               db: Session = Depends(get_db)):
    ReferralService(db).check(user, code)
    return {"valid": True}


@router.post("/claim")
def claim_code(body: ReferralClaimRequest, user=Depends(get_current_user),
               db: Session = Depends(get_db)):
    ReferralService(db).claim(user, body.code)
    return {"claimed": True}
