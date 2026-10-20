#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for /api/referral."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class ReferralInvitee(BaseModel):
    label: str
    status: Literal["pending", "activated", "subscribed"]
    bamboo: int
    created_at: datetime


class ReferralSummary(BaseModel):
    code: str
    link: str
    invited: int
    activated: int
    bamboo_earned: int
    monthly_cap: int
    monthly_used: int
    invitees: list[ReferralInvitee]


class ReferralClaimRequest(BaseModel):
    code: str
