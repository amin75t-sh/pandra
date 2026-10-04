#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for phone/OTP authentication (requests + responses)."""
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator


# ---- requests ---------------------------------------------------------------
class RequestOtpRequest(BaseModel):
    phone: str = Field(min_length=3, max_length=32)


class VerifyOtpRequest(BaseModel):
    phone: str = Field(min_length=3, max_length=32)
    code: str = Field(min_length=1, max_length=12)


class UpdateMeRequest(BaseModel):
    display_name: str = Field(max_length=80)
    grade: str = Field(max_length=40)
    field: str = Field(max_length=40)

    @field_validator("display_name", "grade", "field")
    @classmethod
    def strip_and_require_value(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("این فیلد الزامی است.")
        return value


# ---- responses --------------------------------------------------------------
class RequestOtpResponse(BaseModel):
    sent: bool
    expires_in: int  # seconds until the code expires
    # populated only in dev mode so the flow is testable without a real SMS
    dev_code: Optional[str] = None


class UserPublic(BaseModel):
    id: str
    phone: str
    display_name: Optional[str] = None
    grade: Optional[str] = None
    field: Optional[str] = None
    is_complete: bool
    created_at: Optional[datetime] = None


class VerifyOtpResponse(BaseModel):
    token: str
    is_new_user: bool
    user: UserPublic
