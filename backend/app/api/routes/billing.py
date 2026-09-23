#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Purchase and entitlement endpoints: /api/app/billing.

`GET /me` exists so the UI can show a lock *before* a learner walks into a 402.
"""
import logging

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import gateways
from backend.app.services.billing.billing_service import BillingService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.schemas.billing import (
    CheckoutRequest, CheckoutResponse, MeResponse, PlanOut, PlansResponse)

log = logging.getLogger("billing")
router = APIRouter(prefix="/api/app/billing", tags=["billing"])


@router.get("/plans", response_model=PlansResponse)
def list_plans(channel: str = Query(default="web"),
               user=Depends(get_current_user), db: Session = Depends(get_db)):
    plans = BillingRepository(db).purchasable_plans()
    return PlansResponse(
        plans=[PlanOut(id=p.id, key=p.key, title_fa=p.title_fa,
                       price_rials=p.price_rials, duration_days=p.duration_days,
                       limits=p.limits or {}) for p in plans],
        gateways=gateways.available_gateways(channel))


@router.post("/checkout", response_model=CheckoutResponse)
def checkout(req: CheckoutRequest, user=Depends(get_current_user),
             db: Session = Depends(get_db)):
    payment, redirect_url = BillingService(db).checkout(
        user.id, req.plan_id, req.channel)
    return CheckoutResponse(payment_id=payment.id, redirect_url=redirect_url)


@router.get("/callback/{gateway}")
def callback(gateway: str, request: Request, db: Session = Depends(get_db)):
    """The learner comes back from the gateway.

    The query string is never proof of payment — it only says which transaction
    to ask about. `handle_callback` does the server-to-server verification.
    """
    payment = BillingService(db).handle_callback(gateway, dict(request.query_params))
    base = (settings.PAYMENT_CALLBACK_BASE_URL or settings.PUBLIC_BASE_URL).rstrip("/")
    return RedirectResponse(
        url=f"{base}/app/plans/callback?status={payment.status}", status_code=303)


@router.get("/me", response_model=MeResponse)
def me(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return MeResponse(**EntitlementService(db).snapshot(user.id))
