#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Request/response shapes for /api/app/billing."""
from typing import Any, Optional
from pydantic import BaseModel, Field


class PlanOut(BaseModel):
    id: str
    key: str
    title_fa: str
    price_rials: int
    duration_days: int
    limits: dict


class PlansResponse(BaseModel):
    plans: list[PlanOut]
    gateways: list[str]


class CheckoutRequest(BaseModel):
    plan_id: str
    channel: str = Field(default="web")


class CheckoutResponse(BaseModel):
    payment_id: str
    redirect_url: str


class MeResponse(BaseModel):
    plan: dict
    features: dict
