#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for phone/OTP authentication (requests + responses)."""
from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


# ---- requests ---------------------------------------------------------------
class RequestOtpRequest(BaseModel):
    phone: str = Field(min_length=3, max_length=32)


class VerifyOtpRequest(BaseModel):
    phone: str = Field(min_length=3, max_length=32)
    code: str = Field(min_length=1, max_length=12)
    visit_token: Optional[str] = Field(default=None, max_length=128)


class UpdateMeRequest(BaseModel):
    # `field` is optional at the schema level so primary learners (who have no
    # رشته) are valid; AuthService enforces it for high-school grades.
    display_name: Optional[str] = Field(default=None, max_length=80)
    grade: str = Field(max_length=40)
    field: Optional[str] = Field(default=None, max_length=40)

    @field_validator("grade")
    @classmethod
    def strip_and_require_grade(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("این فیلد الزامی است.")
        return value

    @field_validator("display_name", "field")
    @classmethod
    def strip_optional(cls, value):
        if value is None:
            return None
        value = value.strip()
        return value or None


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


class GradeChoice(BaseModel):
    grade: int = Field(ge=1, le=12)
    label: str
    state: Literal["available", "interest", "retry"]
    requires_field: bool


class GradeInterestRequest(BaseModel):
    grade: int = Field(ge=1, le=12)


class GradeInterestResponse(BaseModel):
    registered: bool = True


class CapabilitiesResponse(BaseModel):
    primary_grades: List[str] = Field(default_factory=list)
    primary_active: bool = False
    primary_learning: bool = False
    grades: List[GradeChoice] = Field(default_factory=list)
