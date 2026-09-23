#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Push devices: /api/app/devices.

`register` is the Android app's own call and carries no session — the app has
none (see app/pandra_bot/twa-integration.md). `claim` and `unlink` are the web
app's, made with the learner's bearer token; they are what ties an install to
a phone number and unties it again at logout.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.api.routes.auth import get_current_user
from backend.app.database import get_db
from backend.app.schemas.devices import (ClaimDeviceRequest, ClaimDeviceResponse,
                                         RegisterDeviceRequest, UnlinkDeviceRequest)
from backend.app.services.push.push_service import PushService

router = APIRouter(prefix="/api/app/devices", tags=["devices"])


@router.post("/register", status_code=204)
def register(req: RegisterDeviceRequest, db: Session = Depends(get_db)):
    PushService(db).register(install_id=req.install_id, secret=req.secret,
                             fcm_token=req.fcm_token, platform=req.platform,
                             app_version=req.app_version)


@router.post("/claim", response_model=ClaimDeviceResponse)
def claim(req: ClaimDeviceRequest, user=Depends(get_current_user),
          db: Session = Depends(get_db)):
    device = PushService(db).claim(user, req.claim)
    return ClaimDeviceResponse(install_id=device.install_id)


@router.post("/unlink", status_code=204)
def unlink(req: UnlinkDeviceRequest, user=Depends(get_current_user),
           db: Session = Depends(get_db)):
    PushService(db).unlink(user, req.install_id)
