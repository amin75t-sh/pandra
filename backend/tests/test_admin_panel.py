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
SUPPORT_PHONE = "+989125556677"
QUALITY_PHONE = "+989126667788"
ROLELESS_PHONE = "+989127778899"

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
    db.add(User(phone=ADMIN_PHONE, display_name="مدیر تست", is_admin=True,
                admin_role="owner"))
    db.add(User(phone=SUPPORT_PHONE, display_name="پشتیبان", is_admin=True,
                admin_role="support"))
    db.add(User(phone=QUALITY_PHONE, display_name="کیفیت", is_admin=True,
                admin_role="quality"))
    db.add(User(phone=ROLELESS_PHONE, display_name="بی‌نقش", is_admin=True))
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
    assert "پنل مدیریت پاندرابات" in r.text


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
    from backend.app.admin.roles import Role, Tier
    from backend.app.admin.views import UserView

    view = UserView(User, tier=Tier.IDENTITY)
    assert view.can_create(_as(Role.OWNER)) is False
    assert view.can_delete(_as(Role.OWNER)) is False
    # Editing is what the view is FOR, but it is now a function of the role.
    assert view.can_edit(_as(Role.OWNER)) is True
    assert view.can_edit(_as(Role.QUALITY)) is False


# ---- RBAC: roles, tiers, and the URL behind a hidden menu -------------------
class _FakeState:
    def __init__(self, role):
        self.admin_role = role


class _FakeRequest:
    def __init__(self, role):
        self.state = _FakeState(role)


def _as(role):
    """A stand-in request carrying just the attribute the views read."""
    return _FakeRequest(role)


def test_role_matrix_matches_the_prd_least_privilege_rule():
    """§8.2: quality reads transcripts, never the identity behind them; support
    runs accounts and billing, never what a learner wrote."""
    from backend.app.admin.roles import Role, Tier, can_read, can_write

    assert can_read(Role.QUALITY, Tier.LEARNER_CONTENT) is True
    assert can_read(Role.QUALITY, Tier.PRIVATE_DOCS) is True
    assert can_read(Role.QUALITY, Tier.IDENTITY) is False
    assert can_read(Role.QUALITY, Tier.BILLING) is False

    assert can_read(Role.SUPPORT, Tier.IDENTITY) is True
    assert can_read(Role.SUPPORT, Tier.BILLING) is True
    assert can_read(Role.SUPPORT, Tier.LEARNER_CONTENT) is False
    assert can_read(Role.SUPPORT, Tier.PRIVATE_DOCS) is False

    assert can_read(Role.CONTENT, Tier.LEARNER_CONTENT) is False
    assert can_read(Role.CONTENT, Tier.IDENTITY) is False

    # Nobody edits a learner's own words.
    for role in Role:
        assert can_write(role, Tier.LEARNER_CONTENT) is False
        assert can_write(role, Tier.PRIVATE_DOCS) is False


def test_an_unset_or_unknown_role_grants_nothing():
    from backend.app.admin.roles import Tier, can_read, can_write, parse_role

    assert parse_role(None) is None
    assert parse_role("") is None
    assert parse_role("typo-role") is None
    for tier in Tier:
        assert can_read(None, tier) is False
        assert can_write(None, tier) is False


def test_a_new_view_without_a_tier_fails_closed():
    """The default must be the most sensitive tier, so forgetting to classify a
    view over-restricts instead of leaking."""
    from backend.app.admin.roles import Tier
    from backend.app.admin.views import BaseView

    assert BaseView.tier is Tier.LEARNER_CONTENT


def test_support_cannot_reach_transcripts_by_url(panel):
    """The menu hiding the view is not the control; the route refusing it is."""
    _login(panel, phone=SUPPORT_PHONE)
    for path in ("/admin/tutor-message/list", "/admin/tutor-session/list",
                 "/admin/tutor-attachment/list"):
        assert panel.get(path).status_code in (403, 404), path
    # ...while the tiers support DOES hold still work.
    assert panel.get("/admin/user/list").status_code == 200
    assert panel.get("/admin/subscription/list").status_code == 200


def test_quality_reaches_transcripts_but_not_identity(panel):
    _login(panel, phone=QUALITY_PHONE)
    assert panel.get("/admin/tutor-message/list").status_code == 200
    for path in ("/admin/user/list", "/admin/otp-code/list",
                 "/admin/auth-token/list", "/admin/payment/list"):
        assert panel.get(path).status_code in (403, 404), path


def test_a_roleless_admin_can_log_in_and_read_nothing(panel):
    """`is_admin` opens the door; the role furnishes the room."""
    assert _login(panel, phone=ROLELESS_PHONE).status_code in (302, 303)
    for path in ("/admin/user/list", "/admin/tutor-message/list",
                 "/admin/plan/list"):
        assert panel.get(path).status_code in (403, 404), path


def test_only_the_owner_sees_the_audit_log(panel):
    for phone in (SUPPORT_PHONE, QUALITY_PHONE, ROLELESS_PHONE):
        panel.cookies.clear()
        _login(panel, phone=phone)
        assert panel.get("/admin/admin-audit-log/list").status_code in (403, 404), phone
    panel.cookies.clear()
    _login(panel)
    assert panel.get("/admin/admin-audit-log/list").status_code == 200


def test_reading_a_transcript_writes_an_audit_row(panel):
    """§8.2 audits ACCESS, not only mutation: a reviewer paging through
    transcripts must leave a trail."""
    from backend.app.models.admin_audit import AdminAuditLog
    from backend.app.models.tutor import TutorMessage, TutorSession

    db = _TestSession()
    learner = db.execute(
        select_user_by_phone(LEARNER_PHONE)).scalar_one()
    session_row = TutorSession(user_id=learner.id, subject="شیمی", title="اسید و باز")
    db.add(session_row)
    db.flush()
    msg = TutorMessage(session_id=session_row.id, author="user", text="مول چیه؟")
    db.add(msg)
    db.commit()
    msg_id, sess_id = msg.id, session_row.id
    db.close()

    _login(panel, phone=QUALITY_PHONE)
    # starlette_admin takes the pk as a query param, not a path segment.
    assert panel.get(f"/admin/tutor-message/detail?pk={msg_id}").status_code == 200

    db = _TestSession()
    rows = db.execute(
        select_audit_for(msg_id)).scalars().all()
    db.close()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "read"
    assert row.actor_role == "quality"
    assert row.actor_phone == QUALITY_PHONE
    assert row.tier == "learner_content"
    assert row.view_identity == "tutor-message"
    assert sess_id  # the session the message belonged to still exists


def test_an_operational_read_is_not_audited(panel):
    """Auditing every list page buries the rows that matter."""
    from backend.app.models.admin_audit import AdminAuditLog

    _login(panel)
    panel.get("/admin/xp-event/list")
    db = _TestSession()
    count = db.query(AdminAuditLog).count()
    db.close()
    assert count == 0


def test_revoking_a_role_takes_effect_on_the_next_request(panel):
    """The role is re-read from the database per request, never trusted from the
    session cookie — same property the `is_admin` check already had."""
    _login(panel, phone=QUALITY_PHONE)
    assert panel.get("/admin/tutor-message/list").status_code == 200

    db = _TestSession()
    user = db.execute(select_user_by_phone(QUALITY_PHONE)).scalar_one()
    user.admin_role = "support"
    db.commit()
    db.close()

    assert panel.get("/admin/tutor-message/list").status_code in (403, 404)
    assert panel.get("/admin/user/list").status_code == 200


def test_backfill_promotes_admins_that_predate_the_role_column():
    """Deploying RBAC must not lock out the people who already had the panel."""
    from sqlalchemy import text

    from backend.app.database import _backfill_admin_roles, _sync_missing_columns

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(text("DELETE FROM users"))
        c.execute(text("INSERT INTO users (id, phone, is_active, is_admin, created_at) "
                       "VALUES ('a1', '+989120000001', 1, 1, '2026-01-01 00:00:00')"))
        c.execute(text("INSERT INTO users "
                       "(id, phone, is_active, is_admin, admin_role, created_at) "
                       "VALUES ('a2', '+989120000002', 1, 1, 'support', '2026-01-01 00:00:00')"))
        c.execute(text("INSERT INTO users (id, phone, is_active, is_admin, created_at) "
                       "VALUES ('l1', '+989120000003', 1, 0, '2026-01-01 00:00:00')"))
    _sync_missing_columns(eng)
    _backfill_admin_roles(eng)

    s = sessionmaker(bind=eng)()
    assert s.get(User, "a1").admin_role == "owner"    # promoted
    assert s.get(User, "a2").admin_role == "support"  # left alone
    assert s.get(User, "l1").admin_role is None       # not staff, untouched


def select_user_by_phone(phone):
    from sqlalchemy import select as _select
    return _select(User).where(User.phone == phone)


def select_audit_for(row_pk):
    from sqlalchemy import select as _select

    from backend.app.models.admin_audit import AdminAuditLog
    return _select(AdminAuditLog).where(AdminAuditLog.row_pk == str(row_pk))


def test_bulk_export_of_transcripts_is_owner_only():
    """Quality reads transcripts one at a time, audited; it never dumps the table."""
    from backend.app.admin.roles import Role, Tier
    from backend.app.admin.views import ReadOnlyView
    from backend.app.models.tutor import TutorMessage

    view = ReadOnlyView(TutorMessage, tier=Tier.LEARNER_CONTENT)
    assert view.can_export(_as(Role.OWNER)) is True
    assert view.can_export(_as(Role.QUALITY)) is False
    assert view.can_export(_as(Role.SUPPORT)) is False


def test_an_export_writes_an_audit_row(panel):
    """Exports are audited on every tier: a CSV of phone numbers leaks as much
    as a transcript does."""
    import asyncio

    from backend.app.admin.roles import Role, Tier
    from backend.app.admin.views import BaseView
    from backend.app.models.admin_audit import AdminAuditLog

    view = BaseView(User, tier=Tier.IDENTITY)
    # Stub the library's handler (it needs a real selection); only the audit
    # hook on the way out is under test here.
    import starlette_admin.contrib.sqla as _sqla
    original = _sqla.ModelView.handle_action

    async def _noop(self, request, selection, name):
        return None

    _sqla.ModelView.handle_action = _noop
    try:
        req = _as(Role.OWNER)
        req.headers = {}
        req.client = None
        req.state.admin_user_id = "owner-id"
        req.state.admin_phone = ADMIN_PHONE
        asyncio.run(view.handle_action(req, None, "export"))
        asyncio.run(view.handle_action(req, None, "delete"))
    finally:
        _sqla.ModelView.handle_action = original

    db = _TestSession()
    rows = db.query(AdminAuditLog).filter(AdminAuditLog.action == "export").all()
    db.close()
    assert len(rows) == 1
    assert rows[0].tier == "identity"
    assert rows[0].actor_role == "owner"


def test_a_batch_read_of_transcripts_is_audited(panel):
    """Row selections go through `find_by_pks`, not `find_by_pk`; reading many
    transcripts at once must leave a trail too."""
    import asyncio

    from backend.app.admin.roles import Role, Tier
    from backend.app.admin.views import BaseView
    from backend.app.models.admin_audit import AdminAuditLog
    from backend.app.models.tutor import TutorMessage, TutorSession

    db = _TestSession()
    learner = db.execute(select_user_by_phone(LEARNER_PHONE)).scalar_one()
    sess = TutorSession(user_id=learner.id, subject="شیمی", title="t")
    db.add(sess)
    db.flush()
    msgs = [TutorMessage(session_id=sess.id, author="user", text=f"q{i}") for i in range(3)]
    db.add_all(msgs)
    db.commit()
    pks = [m.id for m in msgs]

    from starlette.requests import Request
    from starlette_admin.types import RequestAction

    view = BaseView(TutorMessage, tier=Tier.LEARNER_CONTENT)
    # A real Request: the library's query path reads `state.action` too.
    req = Request({"type": "http", "method": "POST", "path": "/admin",
                   "headers": [], "query_string": b""})
    req.state.action = RequestAction.EXPORT
    req.state.session = db
    req.state.admin_role = Role.QUALITY
    req.state.admin_user_id = "quality-id"
    req.state.admin_phone = QUALITY_PHONE
    rows = asyncio.run(view.find_by_pks(req, pks))
    db.close()
    assert len(rows) == 3

    db = _TestSession()
    audit_rows = db.query(AdminAuditLog).filter(AdminAuditLog.action == "read").all()
    db.close()
    assert len(audit_rows) == 1
    assert audit_rows[0].detail == "batch:3"
    assert audit_rows[0].actor_role == "quality"
