#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Frontend releases: the PWA's update check and the deploy hook that feeds it.

Two audiences, the same split as daily_challenge.py:

* `GET /api/app/version` — every client, signed in or not (the update sheet has
  to reach learners on the login screens too), asks whether its build is behind.
* `POST /internal/app-releases` — the frontend container, on startup, records
  the build it is serving. Not under /api, so nginx never proxies it; reachable
  only as backend:8000 on the compose network, and still token-gated.
"""
import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import forbidden
from backend.app.schemas.app_release import (AppReleaseRegisterRequest,
                                             AppReleaseRegisterResponse,
                                             AppVersionResponse)
from backend.app.services.app_release_service import check_for_update, register_release

log = logging.getLogger("app_release")

router = APIRouter(prefix="/api/app/version", tags=["app-release"])


@router.get("", response_model=AppVersionResponse)
def get_app_version(response: Response,
                    current: Optional[str] = Query(default=None, max_length=64),
                    db: Session = Depends(get_db)):
    # An admin flipping "force" must reach clients on their next check, not
    # whenever some cache in between decides to let go.
    response.headers["Cache-Control"] = "no-store"
    return check_for_update(db, current)


def require_release_token(
        x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token")) -> None:
    """An unset APP_RELEASE_INTERNAL_TOKEN means the endpoint always rejects, so
    an unconfigured deployment fails closed rather than open."""
    expected = settings.APP_RELEASE_INTERNAL_TOKEN
    if (not expected or x_internal_token is None
            or not hmac.compare_digest(x_internal_token.encode("utf-8"),
                                       expected.encode("utf-8"))):
        raise forbidden("INVALID_INTERNAL_TOKEN", "Invalid or missing internal token.")


internal_router = APIRouter(
    prefix="/internal/app-releases", tags=["app-release-internal"],
    include_in_schema=False, dependencies=[Depends(require_release_token)])


@internal_router.post("", response_model=AppReleaseRegisterResponse)
def register(req: AppReleaseRegisterRequest, db: Session = Depends(get_db)):
    row, created = register_release(db, req.version)
    log.info("app_release_registered version=%s created=%s", row.version, created)
    return AppReleaseRegisterResponse(version=row.version, created=created)
