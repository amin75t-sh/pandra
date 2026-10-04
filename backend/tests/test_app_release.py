#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Frontend releases: the deploy hook that records a build, the client's
update check, and the staff panel view that marks a release mandatory."""
import re
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.admin import build_admin
from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models.app_release import AppRelease
from backend.app.models.auth import User
import backend.app.models.billing  # noqa: F401  register the rest of the metadata
import backend.app.models.tutor  # noqa: F401
import backend.app.models.progress  # noqa: F401
import backend.app.models.roadmaps  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.account  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.daily_challenge  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.admin_audit  # noqa: F401
import backend.app.models.push  # noqa: F401

TOKEN = "release-secret"
V1 = "20261001100000-aaaaaaa"
V2 = "20261002100000-bbbbbbb"
V3 = "20261003100000-ccccccc"

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "APP_RELEASE_INTERNAL_TOKEN", TOKEN)
    yield
    app.dependency_overrides.pop(get_db, None)


def _register(version, token=TOKEN):
    headers = {"X-Internal-Token": token} if token is not None else {}
    return client.post("/internal/app-releases", json={"version": version}, headers=headers)


def _check(current):
    return client.get("/api/app/version", params={"current": current})


def _seed(*rows):
    """(version, deployed_offset_minutes, is_force, notes) — offsets fix the
    deploy order independently of how fast the test runs."""
    base = datetime(2026, 10, 1, 12, 0, 0)
    db = _Session()
    for version, offset, is_force, notes in rows:
        db.add(AppRelease(version=version, deployed_at=base + timedelta(minutes=offset),
                          is_force=is_force, notes=notes))
    db.commit()
    db.close()


# ---- registration --------------------------------------------------------------
def test_register_requires_the_token():
    assert _register(V1, token=None).status_code == 403
    assert _register(V1, token="wrong").status_code == 403


def test_register_fails_closed_without_a_configured_token(monkeypatch):
    monkeypatch.setattr(settings, "APP_RELEASE_INTERNAL_TOKEN", "")
    assert _register(V1, token="").status_code == 403


def test_register_is_idempotent_and_makes_the_build_latest():
    assert _register(V1).json() == {"version": V1, "created": True}
    assert _register(V2).json()["created"] is True
    assert _check(V1).json()["latest_version"] == V2
    # Rolling back to V1 re-registers it; it is now what is live.
    assert _register(V1).json() == {"version": V1, "created": False}
    assert _check(V2).json()["latest_version"] == V1
    db = _Session()
    assert db.query(AppRelease).count() == 2
    db.close()


@pytest.mark.parametrize("bad", ["dev", "1.2.3", "2026100110000", "20261001100000-", "x" * 80])
def test_register_rejects_versions_that_do_not_sort(bad):
    assert _register(bad).status_code in (400, 422)


# ---- the client's check ----------------------------------------------------------
def test_no_releases_means_no_update():
    body = _check(V1).json()
    assert body == {"latest_version": None, "update_available": False,
                    "force": False, "notes": None}


def test_up_to_date_client():
    _seed((V1, 0, False, None))
    body = _check(V1).json()
    assert body["update_available"] is False and body["force"] is False


def test_the_check_is_never_cached():
    _seed((V1, 0, False, None))
    assert _check(V1).headers["cache-control"] == "no-store"


def test_optional_update_carries_the_newest_notes():
    _seed((V1, 0, False, None), (V2, 1, False, "رفع چند اشکال"), (V3, 2, False, None))
    body = _check(V1).json()
    assert body == {"latest_version": V3, "update_available": True,
                    "force": False, "notes": "رفع چند اشکال"}


def test_a_skipped_forced_release_still_forces():
    _seed((V1, 0, False, None), (V2, 1, True, None), (V3, 2, False, None))
    assert _check(V1).json()["force"] is True
    # Already past the forced build: the newer one is optional again.
    body = _check(V2).json()
    assert body["update_available"] is True and body["force"] is False


def test_a_forced_build_that_was_rolled_back_no_longer_forces():
    # V3 went out forced, then V2 was redeployed on top of it.
    _seed((V1, 0, False, None), (V3, 1, True, None), (V2, 2, False, None))
    body = _check(V1).json()
    assert body["latest_version"] == V2
    assert body["update_available"] is True and body["force"] is False


@pytest.mark.parametrize("current", [None, "", "dev", "garbage"])
def test_a_build_the_api_cannot_place_is_never_prompted(current):
    _seed((V1, 0, True, None))
    params = {} if current is None else {"current": current}
    body = client.get("/api/app/version", params=params).json()
    assert body["latest_version"] == V1
    assert body["update_available"] is False and body["force"] is False


def test_the_check_needs_no_sign_in():
    _seed((V1, 0, False, None))
    assert _check(V1).status_code == 200


# ---- staff panel -------------------------------------------------------------------
PASSWORD = "staff-password-for-tests"
OWNER = "+989121112233"
CONTENT = "+989126667788"


@pytest.fixture
def panel(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_PANEL_ENABLED", True)
    monkeypatch.setattr(settings, "ADMIN_PANEL_PASSWORD", PASSWORD)
    monkeypatch.setattr(settings, "ADMIN_PANEL_SECRET", "test-secret-key-0123456789abcdef")
    db = _Session()
    db.add(User(phone=OWNER, is_admin=True, admin_role="owner"))
    db.add(User(phone=CONTENT, is_admin=True, admin_role="content"))
    db.commit()
    db.close()
    _seed((V1, 0, False, None))
    admin_app = FastAPI()
    build_admin(_Session).mount_to(admin_app)
    return TestClient(admin_app)


def _csrf(page) -> str:
    return re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)


def _login(c, phone=OWNER):
    page = c.get("/admin/login")
    c.post("/admin/login", data={"username": phone, "password": PASSWORD,
                                 "csrftoken": _csrf(page)})


def _release_id() -> str:
    db = _Session()
    try:
        return db.query(AppRelease).filter_by(version=V1).one().id
    finally:
        db.close()


def test_owner_marks_a_release_forced_with_notes(panel):
    _login(panel)
    assert "نسخه‌های اپ" in panel.get("/admin/").text
    pk = _release_id()
    form = panel.get("/admin/app-release/edit", params={"pk": pk})
    assert form.status_code == 200
    assert 'name="is_force"' in form.text and 'name="notes"' in form.text
    assert 'name="version"' not in form.text
    res = panel.post("/admin/app-release/edit", params={"pk": pk},
                     data={"csrftoken": _csrf(form), "is_force": "on",
                           "notes": "نسخهٔ امن‌تر"},
                     follow_redirects=False)
    assert res.status_code == 303
    db = _Session()
    row = db.get(AppRelease, pk)
    assert (row.is_force, row.notes, row.version) == (True, "نسخهٔ امن‌تر", V1)
    db.close()


def test_releases_are_never_created_or_deleted_by_hand(panel):
    _login(panel)
    assert panel.get("/admin/app-release/create").status_code in (302, 303, 403)


def test_content_role_sees_releases_but_cannot_force_one(panel):
    _login(panel, CONTENT)
    assert panel.get("/admin/app-release/list").status_code == 200
    assert panel.get("/admin/app-release/edit", params={"pk": _release_id()}).status_code in (302, 303, 403)
