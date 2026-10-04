#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Frontend releases: record each deploy, and tell a client whether to update.

The rules the update sheet relies on:

* "Latest" is the most recently *deployed* build, not the highest version — so
  redeploying an older image (a rollback) makes it latest again.
* A client is behind whenever its build differs from latest.
* The update is mandatory when any release newer than the client's build, up to
  and including latest, is marked forced. Skipping past a forced release does
  not get a client out of it; a forced build that was rolled back no longer
  counts, because it is newer than latest.
"""
import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.app_release import AppRelease
from backend.app.schemas.app_release import VERSION_PATTERN, AppVersionResponse

_VERSION_RE = re.compile(VERSION_PATTERN)


def is_valid_version(version: Optional[str]) -> bool:
    return bool(version) and len(version) <= 64 and bool(_VERSION_RE.match(version))


def register_release(db: Session, version: str) -> tuple[AppRelease, bool]:
    """Record that `version` is now live. Idempotent: an already-known build only
    has its `deployed_at` bumped. Returns the row and whether it was new."""
    now = datetime.now(timezone.utc)
    row = db.query(AppRelease).filter(AppRelease.version == version).one_or_none()
    if row is not None:
        row.deployed_at = now
        db.commit()
        return row, False
    row = AppRelease(version=version, deployed_at=now, created_at=now)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Two replicas of the same image registering at once: the other one won
        # the insert, so this is just a redeploy of a known build.
        db.rollback()
        row = db.query(AppRelease).filter(AppRelease.version == version).one()
        row.deployed_at = now
        db.commit()
        return row, False
    return row, True


def latest_release(db: Session) -> Optional[AppRelease]:
    return (db.query(AppRelease)
            .order_by(AppRelease.deployed_at.desc(), AppRelease.version.desc())
            .first())


def check_for_update(db: Session, current: Optional[str]) -> AppVersionResponse:
    latest = latest_release(db)
    if latest is None:
        return AppVersionResponse()
    # A build this API cannot place (a dev build, a hand-rolled version) is
    # never told to update: comparing it would be guesswork.
    if not is_valid_version(current) or current == latest.version:
        return AppVersionResponse(latest_version=latest.version)

    pending = (db.query(AppRelease)
               .filter(AppRelease.version > current,
                       AppRelease.version <= latest.version)
               .order_by(AppRelease.version.desc())
               .all())
    notes = next((r.notes.strip() for r in pending if r.notes and r.notes.strip()), None)
    return AppVersionResponse(
        latest_version=latest.version,
        update_available=True,
        force=any(r.is_force for r in pending),
        notes=notes,
    )
