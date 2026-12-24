#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Request/response shapes for /api/app/billing."""
from typing import Any, Optional
from pydantic import BaseModel, Field, model_validator


class PlanOut(BaseModel):
    id: str
    key: str
    title_fa: str
    price_rials: int
    duration_days: int
    limits: dict
    period_credits: Optional[int] = None
    is_featured: bool = False


class CreditPackOut(BaseModel):
    id: str
    key: str
    title_fa: str
    credits: int
    price_rials: int


class PlansResponse(BaseModel):
    plans: list[PlanOut]
    credit_packs: list[CreditPackOut] = Field(default_factory=list)
    gateways: list[str]
    # True only on Bazaar while the code feature is configured: the client
    # shows the discount field only where a code can actually be honoured.
    dynamic_discount: bool = False


class CheckoutRequest(BaseModel):
    """Buys exactly one thing: a plan or a bamboo pack."""
    plan_id: Optional[str] = None
    credit_pack_id: Optional[str] = None
    # `payments.channel` is String(16): anything longer was a 500 from the
    # database on PostgreSQL rather than a validation error here.
    channel: str = Field(default="web", max_length=16, pattern=r"^[a-z0-9_-]+$")
    # Optional coupon, only honoured on the Bazaar channel. Left unvalidated
    # here so an unknown/mistyped code is a clear coupon error, not a 422.
    discount_code: Optional[str] = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.plan_id is None) == (self.credit_pack_id is None):
            raise ValueError("دقیقاً یکی از plan_id یا credit_pack_id لازم است.")
        return self


class CheckoutResponse(BaseModel):
    payment_id: str
    redirect_url: str


class DiscountValidateRequest(BaseModel):
    """Preview a coupon against exactly one purchasable thing."""
    code: str = Field(min_length=1, max_length=32)
    plan_id: Optional[str] = None
    credit_pack_id: Optional[str] = None
    channel: str = Field(default="bazaar", max_length=16)

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.plan_id is None) == (self.credit_pack_id is None):
            raise ValueError("دقیقاً یکی از plan_id یا credit_pack_id لازم است.")
        return self


class DiscountValidateResponse(BaseModel):
    valid: bool
    code: str
    discount_rials: int = 0
    final_price_rials: int = 0
    message: Optional[str] = None


class MeResponse(BaseModel):
    plan: dict
    features: dict
    credits: dict
    # Real free-policy facts for the B2 UI (welcome 30 + monthly 10).
    free_credit: Optional[dict] = None


class BazaarVerifyRequest(BaseModel):
    """What the Android app's SubscriptionVerifier posts after a Bazaar
    purchase. `order` is the Payment id `checkout` put on the purchase link;
    the rest is Poolakey's PurchaseInfo, passed through."""
    order: str = Field(min_length=1, max_length=64)
    product_id: str = Field(min_length=1, max_length=128)
    purchase_token: str = Field(min_length=1, max_length=512)
    payload: Optional[str] = Field(default=None, max_length=128)
    order_id: Optional[str] = Field(default=None, max_length=128)
    package_name: Optional[str] = Field(default=None, max_length=128)
    purchase_time: Optional[int] = None
    purchase_state: Optional[str] = Field(default=None, max_length=16)
    original_json: Optional[str] = Field(default=None, max_length=8192)
    data_signature: Optional[str] = Field(default=None, max_length=2048)


class BazaarVerifyResponse(BaseModel):
    status: str
    ends_at: Optional[str] = None


class MyketVerifyRequest(BazaarVerifyRequest):
    """The same signed purchase envelope, produced by Myket's Purchase API."""


class MyketVerifyResponse(BazaarVerifyResponse):
    """A consumable has no store-owned end date; the plan duration applies."""


class OrderPurchaseResponse(BaseModel):
    """What an order buys at a store: the product the app should launch and
    whether it consumes it afterwards (bamboo packs and Myket plans). A
    discounted Bazaar order also carries the signed price for the store."""
    sku: str
    consumable: bool
    price_rials: Optional[int] = None
    dynamic_price_token: Optional[str] = None
