#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gateway adapters. The mock is what the rest of the suite exercises, so its
idempotency and amount checks have to be real, not convenient."""
import pytest

from backend.app.config import settings
from backend.app.models.billing import Payment
from backend.app.services.billing import gateways


def _payment(**kw) -> Payment:
    base = dict(id="pay1", user_id="u1", plan_id="p1", amount_rials=500_000,
                gateway="mock", channel="web", status="pending")
    base.update(kw)
    return Payment(**base)


def test_mock_start_issues_a_ref_and_an_in_app_redirect():
    res = gateways.MockGateway().start(_payment(), "http://x/callback")
    assert res.gateway_ref
    assert "callback" in res.redirect_url or res.redirect_url.startswith("http")


def test_mock_verify_reports_paid_when_the_fake_form_says_so():
    p = _payment(gateway_ref="ref1")
    v = gateways.MockGateway().verify(p, {"result": "ok", "ref": "ref1"})
    assert v.status == "paid"
    assert v.amount_rials == p.amount_rials
    assert v.gateway_ref == "ref1"


def test_mock_verify_reports_failed_on_cancel():
    p = _payment(gateway_ref="ref1")
    assert gateways.MockGateway().verify(p, {"result": "cancel"}).status == "failed"


def test_mock_verify_refuses_an_amount_that_does_not_match():
    """A silent Rial/Toman mismatch must fail loudly rather than activate."""
    p = _payment(gateway_ref="ref1")
    v = gateways.MockGateway().verify(p, {"result": "ok", "ref": "ref1",
                                          "amount": 50_000})
    assert v.status == "failed"


def test_zarinpal_is_fail_closed_without_a_merchant_id():
    original = settings.ZARINPAL_MERCHANT_ID
    settings.ZARINPAL_MERCHANT_ID = ""
    try:
        with pytest.raises(RuntimeError):
            gateways.get_redirect_gateway("zarinpal")
    finally:
        settings.ZARINPAL_MERCHANT_ID = original


def test_unknown_gateway_name_raises():
    with pytest.raises(RuntimeError):
        gateways.get_redirect_gateway("paypal")


def test_web_channel_offers_only_the_configured_redirect_gateway():
    original = settings.PAYMENT_GATEWAY
    settings.PAYMENT_GATEWAY = "mock"
    try:
        assert gateways.available_gateways("web") == ["mock"]
    finally:
        settings.PAYMENT_GATEWAY = original


def test_store_channels_never_offer_a_web_gateway():
    """Store policy forbids selling digital goods through another route, so this
    filter is a requirement rather than a nicety."""
    assert "zarinpal" not in gateways.available_gateways("bazaar")
    assert "mock" not in gateways.available_gateways("myket")


def test_store_gateways_have_no_start_method():
    """IAP purchases begin on the client; a `start` here would be a lie that
    later shows up as NotImplementedError."""
    assert not hasattr(gateways.StoreBillingGateway, "start")
