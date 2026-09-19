#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Staff admin panel: mounting gate, login, RTL/Persian rendering, read-only posture.

Every assertion goes through a booted app rather than an import, because the
parts most likely to break — the `@core/base.html` override, the Persian gettext
registration, the timezone/locale middleware — only run at render time.
"""
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.admin import build_admin, mount_admin
from backend.app.config import settings
from backend.app.database import Base
from backend.app.models.auth import User
import backend.app.models.tutor  # noqa: F401  register the rest of the metadata
import backend.app.models.progress  # noqa: F401
import backend.app.models.roadmaps  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.account  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.daily_challenge  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401

PASSWORD = "staff-password-for-tests"
ADMIN_PHONE = "+989121112233"
LEARNER_PHONE = "+989124445566"

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture
def panel():
    """A booted app with the panel mounted on a throwaway in-memory database."""
    original = (settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD,
                settings.ADMIN_PANEL_SECRET)
    settings.ADMIN_PANEL_ENABLED = True
    settings.ADMIN_PANEL_PASSWORD = PASSWORD
    settings.ADMIN_PANEL_SECRET = "test-secret-key-0123456789abcdef"

    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    db.add(User(phone=ADMIN_PHONE, display_name="مدیر تست", is_admin=True))
    db.add(User(phone=LEARNER_PHONE, display_name="دانش‌آموز", is_admin=False))
    db.commit()
    db.close()

    app = FastAPI()
    build_admin(_TestSession).mount_to(app)
    yield TestClient(app)

    (settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD,
     settings.ADMIN_PANEL_SECRET) = original


def _login(client, phone=ADMIN_PHONE, password=PASSWORD):
    """GET the form first: the panel's CSRF middleware rejects a bare POST, so a
    login that skips this step tests the middleware, not the credentials."""
    page = client.get("/admin/login")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    return client.post("/admin/login",
                       data={"username": phone, "password": password,
                             "csrftoken": token},
                       follow_redirects=False)


# ---- mounting gate ---------------------------------------------------------
def test_panel_not_mounted_when_flag_is_off():
    original = settings.ADMIN_PANEL_ENABLED
    settings.ADMIN_PANEL_ENABLED = False
    try:
        app = FastAPI()
        assert mount_admin(app, _TestSession) is False
        assert TestClient(app).get("/admin").status_code == 404
    finally:
        settings.ADMIN_PANEL_ENABLED = original


def test_panel_refuses_to_mount_without_a_password():
    original = (settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD)
    settings.ADMIN_PANEL_ENABLED = True
    settings.ADMIN_PANEL_PASSWORD = ""
    try:
        assert mount_admin(FastAPI(), _TestSession) is False
    finally:
        settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD = original


# ---- rendering: RTL + Persian ---------------------------------------------
def test_login_page_renders_rtl_and_persian(panel):
    r = panel.get("/admin/login")
    assert r.status_code == 200
    assert 'dir="rtl"' in r.text
    assert 'lang="fa"' in r.text
    # A chrome string owned by the library's catalog, not by our own labels:
    # proves the `fa` catalog registration actually reached Jinja's gettext.
    assert "ورود به حساب کاربری" in r.text
    assert "شماره موبایل" in r.text


def test_anonymous_request_is_redirected_to_login(panel):
    r = panel.get("/admin/", follow_redirects=False)
    assert r.status_code in (302, 303)
    assert "/admin/login" in r.headers["location"]


# ---- login -----------------------------------------------------------------
def test_login_rejects_a_wrong_password(panel):
    r = _login(panel, password="wrong")
    assert r.status_code not in (302, 303)
    assert "شمارهٔ موبایل یا گذرواژه نادرست است." in r.text


def test_login_rejects_a_non_admin_user_with_the_right_password(panel):
    r = _login(panel, phone=LEARNER_PHONE)
    assert r.status_code not in (302, 303)
    assert panel.get("/admin/", follow_redirects=False).status_code in (302, 303)


def test_login_accepts_an_admin_and_opens_the_panel(panel):
    assert _login(panel).status_code in (302, 303)
    r = panel.get("/admin/")
    assert r.status_code == 200
    assert "پنل مدیریت همدرس" in r.text


def test_login_accepts_a_locally_formatted_phone_number(panel):
    """`normalize_phone` is applied, so staff can type the number as they know it."""
    assert _login(panel, phone="09121112233").status_code in (302, 303)


def test_login_handles_a_non_ascii_password(panel):
    """`secrets.compare_digest` raises TypeError on two non-ASCII `str`s, so an
    operator with a Persian password would get a 500 rather than a rejection."""
    original = settings.ADMIN_PANEL_PASSWORD
    settings.ADMIN_PANEL_PASSWORD = "گذرواژهٔ-مدیر"
    try:
        assert _login(panel, password="گذرواژهٔ-مدیر").status_code in (302, 303)
        # Drop the session rather than POST /admin/logout, which CSRF rejects
        # without a token: an authenticated client is redirected off the login
        # page before any credential is looked at, so the next assertion would
        # pass on a still-logged-in session no matter what password it sent.
        panel.cookies.clear()
        bad = _login(panel, password="گذرواژهٔ-غلط")
        assert bad.status_code not in (302, 303)
        assert "شمارهٔ موبایل یا گذرواژه نادرست است." in bad.text
    finally:
        settings.ADMIN_PANEL_PASSWORD = original


# ---- the is_admin column on a database that predates it ---------------------
def test_is_admin_is_added_to_an_existing_users_table_and_reads_falsy():
    """The flag is nullable precisely so `_sync_missing_columns` can add it to a
    populated table. The rows it back-fills carry NULL, and NULL must read as
    "not staff" — a permission flag that defaulted the other way on upgrade
    would hand every existing learner the panel."""
    from sqlalchemy import inspect, text

    from backend.app.database import _sync_missing_columns

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    with eng.begin() as c:  # the users table as it was before this feature
        c.execute(text("CREATE TABLE users ("
                       " id VARCHAR PRIMARY KEY, phone VARCHAR, is_active BOOLEAN,"
                       " display_name VARCHAR, grade VARCHAR, field VARCHAR,"
                       " created_at DATETIME, last_login_at DATETIME)"))
        c.execute(text("INSERT INTO users (id, phone, is_active) "
                       "VALUES ('u1', '+989120000000', 1)"))

    _sync_missing_columns(eng)

    assert "is_admin" in {c["name"] for c in inspect(eng).get_columns("users")}
    existing = sessionmaker(bind=eng)().get(User, "u1")
    assert existing.is_admin is None
    assert not existing.is_admin


# ---- the list page: pluralized strings, labels, data ------------------------
def test_user_list_renders_with_persian_labels(panel):
    _login(panel)
    r = panel.get("/admin/user/list")
    assert r.status_code == 200
    # `ngettext` runs on a list page (row counters). A catalog built without
    # `plural` raises AttributeError here rather than falling back, so this
    # asserts the catalog is constructed correctly, not merely populated.
    assert "شماره موبایل" in r.text
    assert "نام نمایشی" in r.text


def test_user_list_shows_the_rows(panel):
    _login(panel)
    r = panel.get("/admin/user/list")
    assert ADMIN_PHONE in r.text
    assert "مدیر تست" in r.text


@pytest.mark.parametrize("key", ["user-progress", "tutor-session", "tutor-message",
                                 "xp-event", "otp-code", "auth-token",
                                 "generation-job", "roadmap"])
def test_every_read_only_list_page_renders(panel, key):
    """A registered view whose list page 500s is worse than an unregistered one:
    the converter's per-model field mapping (including the PK fallback it warns
    about for composite/FK primary keys) only executes here."""
    _login(panel)
    assert panel.get(f"/admin/{key}/list").status_code == 200


def test_secret_columns_are_absent_from_the_rendered_page(panel):
    """The exclusion lists are asserted below; this checks they took effect."""
    _login(panel)
    assert "code_hash" not in panel.get("/admin/otp-code/list").text
    assert "token_hash" not in panel.get("/admin/auth-token/list").text


# ---- read-only posture -----------------------------------------------------
def test_secret_columns_are_never_exposed(panel):
    from backend.app.admin.views import AuthTokenView, OtpCodeView

    assert "token_hash" in AuthTokenView.exclude_fields_from_export
    assert "token_hash" in AuthTokenView.exclude_fields_from_detail
    assert "code_hash" in OtpCodeView.exclude_fields_from_export
    assert "code_hash" in OtpCodeView.exclude_fields_from_detail


def test_derived_tables_reject_writes(panel):
    """A read-only view must refuse the write route, not merely hide the button."""
    _login(panel)
    r = panel.post("/admin/xp-event/create", data={}, follow_redirects=False)
    assert r.status_code in (403, 404, 405)


def test_users_cannot_be_created_or_deleted_from_the_panel(panel):
    from backend.app.admin.views import UserView

    view = UserView(User)
    assert view.can_create(None) is False
    assert view.can_delete(None) is False
    assert view.can_edit(None) is True
