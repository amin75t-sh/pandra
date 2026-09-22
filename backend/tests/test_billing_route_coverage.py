#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Default-deny: every route is classified, on purpose, forever.

If someone adds an expensive endpoint and forgets the paywall, this test fails
instead of the endpoint silently being free. That is the whole point — a gate
you must remember to apply is a gate that leaks.

Two things could let a route slip past that guarantee unnoticed: a route
whose `methods` attribute is empty (a Starlette WebSocket route has no HTTP
verb set) simply vanishes from the per-method scan below, and `/admin` paths
are skipped outright on the assumption the admin panel carries no billable
routes. Both exclusions are asserted empty by dedicated tests rather than
trusted silently, so the day either assumption breaks, this file breaks with
it instead of quietly widening its own blind spot.
"""
import pytest
from starlette.routing import Mount

from backend.app.main import app
from backend.app.api.routes.billing_gate import (
    ROUTE_GATING, EXEMPT_ROUTES, HANDLER_RESOLVED, CheckOnly)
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


def _routes_missing_methods():
    """Routes with a real path that `_app_routes()` cannot enumerate because
    they carry no `methods` set — a Starlette WebSocketRoute is the live
    example this guards against. `_app_routes()` silently drops these via
    `not methods: continue`; this collects them so their absence can be
    asserted rather than assumed.

    `Mount` is deliberately excluded here, not silently — a mount (e.g. the
    static `/media/figures` file server) proxies to a sub-application over an
    arbitrary sub-path space, not one (method, path) pair, so it was never a
    candidate for a ROUTE_GATING/EXEMPT_ROUTES entry in the first place. A
    WebSocketRoute has none of that excuse: it's still one addressable
    endpoint, just not an HTTP-verb one, and belongs in one of the two maps.
    """
    missing = []
    for route in app.routes:
        if isinstance(route, Mount):
            continue
        path = getattr(route, "path", None)
        if not path or path in _IGNORED_PATHS:
            continue
        if not getattr(route, "methods", None):
            missing.append(route)
    return missing


def _admin_paths() -> set[str]:
    """Paths under /admin — the one path-prefix `_app_routes()` skips
    unconditionally, on the assumption that the admin panel has no billable
    routes. Collected here so that assumption is asserted, not trusted."""
    paths = set()
    for route in app.routes:
        path = getattr(route, "path", None)
        if path and path.startswith("/admin"):
            paths.add(path)
    return paths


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
        if isinstance(value, CheckOnly):
            assert value.feature_key in FEATURE_KEYS, route
            continue
        assert value in FEATURE_KEYS or value is HANDLER_RESOLVED, route


def test_no_routes_are_silently_dropped_for_lacking_methods():
    missing = _routes_missing_methods()
    assert not missing, (
        "These routes have no `methods` attribute (e.g. a WebSocket route) "
        "and are invisible to _app_routes()'s per-method scan — that scan's "
        "`if not methods: continue` would drop them from coverage with no "
        "trace. Give each one its own gated/exempt classification decision "
        f"instead of letting this test's blind spot swallow it: {missing}")


def test_no_admin_routes_exist_unclassified():
    admin_paths = _admin_paths()
    assert not admin_paths, (
        "_app_routes() has always skipped /admin paths outright, on the "
        "assumption the admin panel carries no billable routes (e.g. an "
        "admin-triggered 'regenerate this learner's roadmap' action). That "
        "assumption just broke — decide whether these routes need "
        "ROUTE_GATING/EXEMPT_ROUTES entries, and either classify them (with "
        "the /admin skip narrowed) or extend the skip deliberately with a "
        f"comment saying why it's still safe: {sorted(admin_paths)}")
