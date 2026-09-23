#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Login for the staff admin panel.

Deliberately NOT the learners' phone/OTP flow. That flow issues 30-day bearer
tokens to anyone who can receive an SMS; the panel needs a credential a learner
cannot obtain by signing up. So a staff login is two independent facts:

  1. a shared staff password (`ADMIN_PANEL_PASSWORD`, never in the database), and
  2. a `users` row with `is_admin` set.

Neither alone opens the panel, and the `is_admin` check runs on every request —
clearing the flag logs that person out on their next click, with no token to
revoke.

`users.admin_role` is re-read on that same request for the same reason. It is
deliberately NOT copied into the session cookie: a role in the cookie would
outlive a demotion until the session expired, which is precisely the property the
per-request `is_admin` read exists to avoid. The resolved role is published on
`request.state` for the views to read (see `backend/app/admin/views.py`).
"""
import logging
import secrets

from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import Response
from starlette_admin.auth import AdminUser, AuthProvider
from starlette_admin.exceptions import LoginFailed

from backend.app.admin.roles import parse_role
from backend.app.config import settings
from backend.app.models.auth import User
from backend.app.utils.phone import normalize_phone

log = logging.getLogger("admin.auth")

_SESSION_KEY = "admin_user_id"
# One message for every failure. Telling an attacker whether a phone belongs to
# an admin is a free half of the credential.
_FAILED = "شمارهٔ موبایل یا گذرواژه نادرست است."


class AdminAuthProvider(AuthProvider):
    """Session-cookie auth backed by `users.is_admin` + a shared staff password.

    `session_factory` is the app's `SessionLocal` (or a test's), not the request
    dependency: the panel's routes live outside FastAPI's dependency graph.
    """

    def __init__(self, session_factory, **kwargs) -> None:
        super().__init__(**kwargs)
        self._session_factory = session_factory

    def _admin_user_by_phone(self, phone: str) -> User | None:
        db = self._session_factory()
        try:
            return db.execute(
                select(User).where(User.phone == phone)).scalar_one_or_none()
        finally:
            db.close()

    def _admin_user_by_id(self, user_id: str) -> User | None:
        db = self._session_factory()
        try:
            return db.get(User, user_id)
        finally:
            db.close()

    async def login(self, username: str, password: str, remember_me: bool,
                    request: Request) -> Response | None:
        try:
            phone = normalize_phone(username)
        except ValueError:
            raise LoginFailed(_FAILED) from None

        # Compared first and always, so a wrong password costs the same whether
        # or not the phone exists. Encoded first: `compare_digest` refuses two
        # `str` arguments the moment either holds a non-ASCII codepoint, which
        # would turn a Persian password into a 500 instead of a rejection.
        password_ok = secrets.compare_digest(
            (password or "").encode("utf-8"),
            settings.ADMIN_PANEL_PASSWORD.encode("utf-8"))
        user = self._admin_user_by_phone(phone)

        if not (password_ok and user and user.is_admin and user.is_active):
            log.warning("admin login rejected for %s", phone)
            raise LoginFailed(_FAILED)

        request.session.update({_SESSION_KEY: user.id})
        log.info("admin login: %s (%s)", phone, user.id)
        return None

    async def logout(self, request: Request) -> Response | None:
        request.session.clear()
        return None

    async def authenticate(self, request: Request) -> AdminUser | None:
        """Re-read the flag AND the role from the database on every request.

        The session cookie proves who logged in, never that they are still staff
        and never what they are still allowed to see.
        """
        user_id = request.session.get(_SESSION_KEY)
        if not user_id:
            return None
        user = self._admin_user_by_id(str(user_id))
        if not (user and user.is_admin and user.is_active):
            request.session.clear()
            return None
        # `AdminUser` has no slot for anything but a display name, so the fields
        # the views need travel on the request scope instead. Set here, read by
        # `BaseView.is_accessible` — same request, so no lifetime question.
        request.state.admin_user_id = user.id
        request.state.admin_phone = user.phone
        request.state.admin_role = parse_role(user.admin_role)
        return AdminUser(username=user.display_name or user.phone)
