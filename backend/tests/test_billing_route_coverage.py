#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Default-deny: every route is classified, on purpose, forever.

If someone adds an expensive endpoint and forgets the paywall, this test fails
instead of the endpoint silently being free. That is the whole point — a gate
you must remember to apply is a gate that leaks.
"""
import pytest

from backend.app.main import app
from backend.app.api.routes.billing_gate import (
    ROUTE_GATING, EXEMPT_ROUTES, HANDLER_RESOLVED)
from backend.app.services.billing.features import FEATURE_KEYS

_IGNORED_PATHS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def _app_routes() -> set[tuple[str, str]]:
    found = set()
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if not path or not methods or path in _IGNORED_PATHS:
            continue
        if path.startswith("/admin"):
            continue
        for method in methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            found.add((method, path))
    return found


def test_every_route_is_either_gated_or_explicitly_exempt():
    classified = set(ROUTE_GATING) | set(EXEMPT_ROUTES)
    unclassified = sorted(_app_routes() - classified)
    assert not unclassified, (
        "These routes are neither gated nor exempt. Add each one to "
        "ROUTE_GATING or EXEMPT_ROUTES in backend/app/api/routes/billing_gate.py "
        f"— deciding is the point:\n{unclassified}")


def test_the_map_has_no_stale_entries():
    live = _app_routes()
    stale = sorted((set(ROUTE_GATING) | set(EXEMPT_ROUTES)) - live)
    assert not stale, f"These entries no longer match any route: {stale}"


def test_a_route_is_never_both_gated_and_exempt():
    assert not (set(ROUTE_GATING) & set(EXEMPT_ROUTES))


def test_every_gated_value_is_a_real_feature_key_or_the_handler_sentinel():
    for route, value in ROUTE_GATING.items():
        assert value in FEATURE_KEYS or value is HANDLER_RESOLVED, route
