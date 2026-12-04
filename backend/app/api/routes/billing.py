#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Purchase and entitlement endpoints: /api/app/billing.

`GET /me` exists so the UI can show a lock *before* a learner walks into a 402.
"""
import logging

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import APIError, api_error_response
from backend.app.api.routes.auth import get_current_user
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import gateways
from backend.app.services.billing.billing_service import BillingService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.models.billing import Subscription
from backend.app.schemas.billing import (
    BazaarVerifyRequest, BazaarVerifyResponse, CheckoutRequest, CheckoutResponse,
    CreditPackOut, DiscountValidateRequest, DiscountValidateResponse, MeResponse,
    MyketVerifyRequest, MyketVerifyResponse, OrderPurchaseResponse, PlanOut,
    PlansResponse)

log = logging.getLogger("billing")
router = APIRouter(prefix="/api/app/billing", tags=["billing"])


@router.get("/plans", response_model=PlansResponse)
def list_plans(channel: str = Query(default="web"),
               user=Depends(get_current_user), db: Session = Depends(get_db)):
    repo = BillingRepository(db)
    plans = repo.purchasable_plans()
    packs = repo.purchasable_credit_packs()
    if channel in gateways.STORE_CHANNELS:
        # A store sells only what its console defines: a plan with no SKU
        # there — or a plan SKU that is not a plan, or a pack SKU that is not
        # a bamboo SKU — would show a buy button whose checkout can only
        # answer 400.
        plans = [p for p in plans if gateways.is_store_plan_sku(
            channel, (p.gateway_skus or {}).get(channel))]
        packs = [k for k in packs if gateways.is_bamboo_sku(
            (k.gateway_skus or {}).get(channel))]
    return PlansResponse(
        plans=[PlanOut(id=p.id, key=p.key, title_fa=p.title_fa,
                       price_rials=p.price_rials, duration_days=p.duration_days,
                       limits=p.limits or {}, period_credits=p.period_credits,
                       is_featured=p.is_featured if p.is_featured is not None else False)
               for p in plans],
        credit_packs=[CreditPackOut(id=k.id, key=k.key, title_fa=k.title_fa,
                                    credits=k.credits, price_rials=k.price_rials)
                      for k in packs],
        gateways=gateways.available_gateways(channel),
        # Only Bazaar can carry a code, and only while the feature is actually
        # configured; every other client must not show a field that cannot work.
        dynamic_discount=(channel in gateways.STORE_CHANNELS
                          and channel == "bazaar"
                          and settings.DISCOUNT_CODES_ENABLED
                          and bool(settings.BAZAAR_DISCOUNT_KEY)))


@router.post("/discount/validate", response_model=DiscountValidateResponse)
def validate_discount(req: DiscountValidateRequest, user=Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """Preview a code: 200 with `valid: false` for a refusal the learner can
    act on, so the checkout field can explain it instead of failing the form."""
    return BillingService(db).validate_discount(
        user.id, code=req.code, plan_id=req.plan_id,
        credit_pack_id=req.credit_pack_id, channel=req.channel)


@router.post("/checkout", response_model=CheckoutResponse)
def checkout(req: CheckoutRequest, user=Depends(get_current_user),
             db: Session = Depends(get_db)):
    svc = BillingService(db)
    if req.credit_pack_id is not None:
        payment, redirect_url = svc.checkout_pack(
            user.id, req.credit_pack_id, req.channel, discount_code=req.discount_code)
    else:
        payment, redirect_url = svc.checkout(
            user.id, req.plan_id, req.channel, discount_code=req.discount_code)
    return CheckoutResponse(payment_id=payment.id, redirect_url=redirect_url)


@router.get("/callback/{gateway}")
def callback(gateway: str, request: Request, db: Session = Depends(get_db)):
    """The learner comes back from the gateway.

    The query string is never proof of payment — it only says which transaction
    to ask about. `handle_callback` does the server-to-server verification.
    """
    payment = BillingService(db).handle_callback(gateway, dict(request.query_params))
    base = (settings.PAYMENT_CALLBACK_BASE_URL or settings.PUBLIC_BASE_URL).rstrip("/")
    query = f"status={payment.status}"
    if payment.credit_pack_id and payment.status == "paid":
        query += f"&credits={payment.credits}"
    return RedirectResponse(url=f"{base}/app/plans/callback?{query}", status_code=303)


@router.post("/bazaar/verify", response_model=BazaarVerifyResponse)
def bazaar_verify(req: BazaarVerifyRequest, db: Session = Depends(get_db)):
    """The Android app, straight after a Bazaar purchase (billing/
    SubscriptionVerifier.kt).

    No bearer token: the app has no session. `order` — an unguessable Payment
    id minted by `checkout` for a logged-in learner — is what says whose
    purchase this is, and Bazaar's own API is what says the purchase is real.
    2xx means credited and nothing else does; the app relies on that.
    """
    payment = BillingService(db).verify_store_purchase(
        "bazaar", order=req.order, product_id=req.product_id,
        purchase_token=req.purchase_token, original_json=req.original_json,
        data_signature=req.data_signature, payload=req.payload,
        package_name=req.package_name)
    sub = db.get(Subscription, payment.subscription_id) if payment.subscription_id else None
    return BazaarVerifyResponse(
        status=payment.status,
        ends_at=sub.ends_at.isoformat() if sub is not None else None)


@router.post("/myket/verify", response_model=MyketVerifyResponse)
def myket_verify(req: MyketVerifyRequest, db: Session = Depends(get_db)):
    """Verify a signed Myket consumable before the Android app consumes it."""
    payment = BillingService(db).verify_store_purchase(
        "myket", order=req.order, product_id=req.product_id,
        purchase_token=req.purchase_token, original_json=req.original_json,
        data_signature=req.data_signature, payload=req.payload,
        package_name=req.package_name)
    sub = db.get(Subscription, payment.subscription_id) if payment.subscription_id else None
    return MyketVerifyResponse(
        status=payment.status,
        ends_at=sub.ends_at.isoformat() if sub is not None else None)


@router.get("/orders/{order}/purchase", response_model=OrderPurchaseResponse)
def order_purchase(order: str, store: str = Query(default=""),
                   supports: str = Query(default=""), db: Session = Depends(get_db)):
    """What this order buys at `store`, so the Android app carries no product
    list. No bearer token, like the verify routes: the unguessable order id is
    the credential. A paid order is 409 (the app's verify response may have
    been lost); every other refusal is the same 404. A discounted order's
    signed price is only handed to a client that sends
    `supports=dynamic_price`; with the feature or its key unconfigured that
    order is a 503, never a full-price answer. Never cached."""
    headers = {"Cache-Control": "no-store"}
    try:
        info = BillingService(db).order_purchase(order, store, supports=supports)
    except APIError as exc:
        res = api_error_response(exc.status_code, exc.code, exc.message, exc.details)
        res.headers.update(headers)
        return res
    return JSONResponse(OrderPurchaseResponse(
        sku=info.sku, consumable=info.consumable, price_rials=info.price_rials,
        dynamic_price_token=info.dynamic_price_token).model_dump(), headers=headers)


@router.get("/me", response_model=MeResponse)
def me(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return MeResponse(**EntitlementService(db).snapshot(user.id))
