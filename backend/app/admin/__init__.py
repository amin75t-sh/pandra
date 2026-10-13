#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Staff admin panel (starlette-admin), mounted at `ADMIN_PANEL_BASE_URL`.

Off by default and fail-closed: `mount_admin` returns without touching the app
unless the feature flag is on *and* a staff password is configured, mirroring how
`ADAPTIVE_LEARNING_ENABLED` gates the RQ wiring in `main.py`.

That gate matters more than it looks. The API sets `allow_origins=["*"]`, so a
cookie-authenticated panel on the same origin is something a deployment should
switch on deliberately, not inherit by default.
"""
import logging
import os
import secrets

from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette_admin.contrib.sqla import Admin
from starlette_admin.i18n import I18nConfig, TimezoneConfig

from backend.app.admin import i18n_fa
from backend.app.admin import audit
from backend.app.admin.auth import AdminAuthProvider
from backend.app.admin.theme import PersianTheme
from backend.app.admin.views import build_views
from backend.app.config import settings
from backend.app.database import SessionLocal

log = logging.getLogger("admin")

_TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")


def build_admin(session_factory=None) -> Admin:
    """The configured `Admin`, not yet mounted. Separated so a test can mount it
    onto a throwaway app with its own sessionmaker — the panel's routes live
    outside FastAPI's dependency graph, so `dependency_overrides` cannot reach
    them."""
    session_factory = session_factory or SessionLocal
    i18n_fa.install()

    # An unset secret costs a re-login after each restart and nothing else, which
    # is the same trade ATTACHMENT_URL_SECRET makes.
    secret = settings.ADMIN_PANEL_SECRET or secrets.token_hex(32)

    admin = Admin(
        session_factory,
        title="پنل مدیریت پاندرابات",
        base_url=settings.ADMIN_PANEL_BASE_URL,
        templates_dir=_TEMPLATES_DIR,
        theme=PersianTheme(),
        auth_provider=AdminAuthProvider(session_factory),
        secret_key=secret,
        # `secret_key` only wires CSRF and flash middleware; the session the auth
        # provider writes to needs its own middleware, passed here.
        middlewares=[Middleware(
            SessionMiddleware,
            secret_key=secret,
            session_cookie="hamdars_admin_session",
            max_age=settings.ADMIN_PANEL_SESSION_TTL_SECONDS,
            same_site="lax",
            https_only=settings.ADMIN_PANEL_COOKIE_SECURE,
        )],
        i18n_config=I18nConfig(default_locale=i18n_fa.LOCALE),
        # Rows carry naive UTC timestamps; staff read them in the same calendar
        # the XP day boundary already uses.
        timezone_config=TimezoneConfig(default_timezone=settings.XP_TIMEZONE,
                                       database_timezone="UTC"),
    )
    # The audit writer uses its own session (see backend/app/admin/audit.py),
    # so it needs the factory the panel was built with.
    audit.configure(session_factory)
    for view in build_views():
        admin.add_view(view)
    return admin


def mount_admin(app, session_factory=None) -> bool:
    """Mount the panel onto `app`. Returns whether it was mounted."""
    if not settings.ADMIN_PANEL_ENABLED:
        log.info("admin panel: disabled (ADMIN_PANEL_ENABLED is off)")
        return False
    if not settings.ADMIN_PANEL_PASSWORD:
        log.warning("admin panel: ADMIN_PANEL_ENABLED is on but "
                    "ADMIN_PANEL_PASSWORD is empty — refusing to mount")
        return False
    build_admin(session_factory).mount_to(app)
    log.info("admin panel: mounted at %s", settings.ADMIN_PANEL_BASE_URL)
    return True


__all__ = ["build_admin", "mount_admin"]
