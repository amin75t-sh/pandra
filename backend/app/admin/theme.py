#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Right-to-left Tabler theme for the staff admin panel."""
from starlette.requests import Request
from starlette_admin.theme import DefaultTheme


class PersianTheme(DefaultTheme):
    """starlette-admin's Tabler theme, rendered right-to-left.

    `BaseAdmin` renders whatever this returns onto the page's `<html>` element,
    which is the whole mechanism: `dir="rtl"` there flips text direction, list
    and form flow, and the sidebar, without copying a single template.

    Tabler's bundled stylesheet is the LTR build, so a handful of Bootstrap
    spacing utilities (`ms-*`, `me-*`) still resolve left-to-right. The overrides
    in `templates/base.html` cover the ones the panel actually renders; chasing
    the rest through an LTR bundle is not worth it for a staff-only tool.
    """

    def html_attrs(self, request: Request) -> dict[str, str]:
        return {**super().html_attrs(request), "dir": "rtl"}
