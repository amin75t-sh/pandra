#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Request/response shapes for /api/app/devices."""
from typing import Optional

from pydantic import BaseModel, Field

_ID = r"^[A-Za-z0-9-]{8,64}$"


class RegisterDeviceRequest(BaseModel):
    install_id: str = Field(pattern=_ID)
    secret: str = Field(min_length=32, max_length=128, pattern=r"^[0-9a-f]+$")
    fcm_token: str = Field(min_length=1, max_length=512)
    platform: str = Field(default="android", pattern=r"^(android)$")
    app_version: Optional[str] = Field(default=None, max_length=40)


class ClaimDeviceRequest(BaseModel):
    claim: str = Field(min_length=1, max_length=256)


class ClaimDeviceResponse(BaseModel):
    install_id: str


class UnlinkDeviceRequest(BaseModel):
    install_id: str = Field(pattern=_ID)
