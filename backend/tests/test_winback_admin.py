#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The panel's win-back views: config is editable, records are read-only."""
import asyncio

from starlette_admin import DropDown

from backend.app.admin.views import build_views
from backend.app.models.marketing import MarketingFlow


def _flat(views):
    for view in views:
        if isinstance(view, DropDown):
            yield from _flat(view.views)
        else:
            yield view


def _views():
    return {type(v).__name__: v for v in _flat(build_views())}


def test_winback_views_are_registered():
    names = set(_views())
    assert {"MarketingFlowView", "MarketingStepView",
            "MarketingSendView", "MarketingEventView"} <= names


def test_records_are_read_only():
    views = _views()
    assert views["MarketingSendView"].can_create(None) is False
    assert views["MarketingSendView"].can_edit(None) is False
    assert views["MarketingEventView"].can_delete(None) is False


def test_flow_config_is_editable_but_not_creatable():
    view = _views()["MarketingFlowView"]
    assert view.can_create(None) is False
    assert view.can_delete(None) is False


def test_mark_live_stamps_live_since_and_leaving_live_clears_it():
    view = _views()["MarketingFlowView"]
    flow = MarketingFlow(key="lapsed", title_fa="ساکت", mode="off")
    data = {"mode": "live"}
    asyncio.run(view.before_edit(None, data, flow))
    assert data["live_since"] is not None

    flow.mode = "live"
    flow.live_since = data["live_since"]
    data = {"mode": "off"}
    asyncio.run(view.before_edit(None, data, flow))
    assert data["live_since"] is None
