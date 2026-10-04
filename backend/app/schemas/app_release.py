#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Frontend release registration and the client's "is there an update?" check."""
from typing import Optional

from pydantic import BaseModel, Field

# UTC build timestamp first so string order is build order; an optional git sha
# after it only disambiguates two builds in the same second.
VERSION_PATTERN = r"^\d{14}(-[0-9A-Za-z]{1,40})?$"


class AppReleaseRegisterRequest(BaseModel):
    version: str = Field(pattern=VERSION_PATTERN, max_length=64)


class AppReleaseRegisterResponse(BaseModel):
    version: str
    created: bool


class AppVersionResponse(BaseModel):
    latest_version: Optional[str] = None
    update_available: bool = False
    force: bool = False
    notes: Optional[str] = None
