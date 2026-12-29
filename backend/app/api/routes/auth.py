#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for phone/OTP auth: /api/auth.

Two calls do both login and signup — request-otp then verify-otp; the backend
decides new-vs-existing by the phone. `get_current_user` is the reusable guard
for future protected routes.
"""
import logging
from typing import Optional
from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.errors import unauthorized
from backend.app.repositories.auth_repository import AuthRepository
from backend.app.services.auth_service import AuthService, _user_public
from backend.app.schemas.auth import (
    RequestOtpRequest, RequestOtpResponse, VerifyOtpRequest, VerifyOtpResponse,
    UpdateMeRequest, UserPublic, CapabilitiesResponse,
    GradeInterestRequest, GradeInterestResponse)
from backend.app.services.grade_choices import grade_choices, register_interest
from backend.app.services.primary.access import capabilities as primary_capabilities

log = logging.getLogger("auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])


def _service(db: Session) -> AuthService:
    return AuthService(AuthRepository(db))


def _token_from_header(authorization: Optional[str]) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def get_current_user(authorization: Optional[str] = Header(default=None),
                     db: Session = Depends(get_db)):
    """Parse `Authorization: Bearer <token>` and resolve the user, or 401."""
    user = _service(db).resolve_token(_token_from_header(authorization))
    if user is None:
        raise unauthorized("برای این درخواست باید وارد شوید.", code="INVALID_TOKEN")
    return user


def get_optional_user(authorization: Optional[str] = Header(default=None),
                      db: Session = Depends(get_db)):
    """Like get_current_user but NEVER raises: returns the user for a valid
    bearer token, or None. Lets an endpoint be user-scoped when authenticated
    while preserving unauthenticated (dev/legacy) behavior for callers without a
    token."""
    token = _token_from_header(authorization)
    if not token:
        return None
    return _service(db).resolve_token(token)


# ---- 1. request otp ---------------------------------------------------------
@router.post("/request-otp", response_model=RequestOtpResponse)
def request_otp(req: RequestOtpRequest, db: Session = Depends(get_db)):
    return _service(db).request_otp(req.phone)


# ---- 2. verify otp ----------------------------------------------------------
@router.post("/verify-otp", response_model=VerifyOtpResponse)
def verify_otp(req: VerifyOtpRequest, db: Session = Depends(get_db)):
    return _service(db).verify_otp(req.phone, req.code)


# ---- 3. current user --------------------------------------------------------
@router.get("/me", response_model=UserPublic)
def me(user=Depends(get_current_user)):
    return _user_public(user)


@router.patch("/me", response_model=UserPublic)
def update_me(req: UpdateMeRequest, user=Depends(get_current_user),
              db: Session = Depends(get_db)):
    return _service(db).update_profile(
        user,
        display_name=req.display_name,
        grade=req.grade,
        field=req.field,
    )


@router.get("/capabilities", response_model=CapabilitiesResponse)
def get_capabilities(user=Depends(get_current_user)):
    """Effective Primary V2 capabilities and 1..12 grade catalog."""
    return CapabilitiesResponse(**primary_capabilities(user), grades=grade_choices(user))


@router.post("/grade-interest", response_model=GradeInterestResponse)
def post_grade_interest(
    req: GradeInterestRequest,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Idempotently register interest for a grade that is not yet available."""
    register_interest(db, user, req.grade)
    return GradeInterestResponse(registered=True)
