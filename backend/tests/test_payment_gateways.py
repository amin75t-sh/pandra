#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gateway adapters. The mock is what the rest of the suite exercises, so its
idempotency and amount checks have to be real, not convenient."""
import json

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
    # The mock never leaves the app -- there is no bank to redirect to -- so
    # the redirect target is always our own relative in-app route, not an
    # absolute URL.
    assert res.redirect_url.startswith("/app/plans/mock-pay?")
    assert "callback" in res.redirect_url


def test_mock_verify_reports_paid_when_the_fake_form_says_so():
    p = _payment(gateway_ref="ref1")
    v = gateways.MockGateway().verify(p, {"result": "ok", "ref": "ref1"})
    assert v.status == "paid"
    assert v.amount_rials == p.amount_rials
    assert v.gateway_ref == "ref1"


def test_mock_verify_reports_failed_on_cancel():
    p = _payment(gateway_ref="ref1")
    assert gateways.MockGateway().verify(p, {"result": "cancel"}).status == "failed"


def test_mock_verify_reports_failed_on_unrecognized_result():
    """Anything that is not the fake form's "ok" must be treated as a
    decline, not just an explicit "cancel" -- garbage/unknown values take the
    same fail-closed path."""
    p = _payment(gateway_ref="ref1")
    v = gateways.MockGateway().verify(p, {"result": "garbage"})
    assert v.status == "failed"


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


def test_zarinpal_verify_returns_the_gateway_reported_amount_not_the_input():
    """Task 9's amount guard is `verdict.amount_rials != payment.amount_rials`.
    If verify() echoed the INPUT amount back, that comparison would be
    `x != x` -- structurally always False, so the guard could never fire. It
    must reflect what Zarinpal itself reports it charged, stubbed here so no
    real HTTP call is made."""
    gw = gateways.ZarinpalGateway("merchant-1", sandbox=True)
    gw._post = lambda path, body: {"data": {"code": 100, "amount": 123_456}}
    p = _payment(amount_rials=500_000, gateway_ref="auth1")
    v = gw.verify(p, {"Status": "OK", "Authority": "auth1"})
    assert v.status == "paid"
    assert v.amount_rials == 123_456
    assert v.amount_rials != p.amount_rials


def test_zarinpal_verify_passes_a_matching_gateway_amount_through_unchanged():
    """Paired with the mismatch test above: pins the contract in both
    directions so a future refactor that e.g. hardcodes amount_rials=0 on the
    paid path can't sneak past a test that only ever checks disagreement."""
    gw = gateways.ZarinpalGateway("merchant-1", sandbox=True)
    gw._post = lambda path, body: {"data": {"code": 100, "amount": 500_000}}
    p = _payment(amount_rials=500_000, gateway_ref="auth1")
    v = gw.verify(p, {"Status": "OK", "Authority": "auth1"})
    assert v.status == "paid"
    assert v.amount_rials == 500_000


def test_zarinpal_verify_reports_pending_on_unexpected_response_shape():
    """Valid JSON but the wrong shape (e.g. "data" is a string, not an
    object) must not raise AttributeError out of verify() -- that would be
    the same uncaught-exception failure mode as a transport timeout."""
    gw = gateways.ZarinpalGateway("merchant-1", sandbox=True)
    gw._post = lambda path, body: {"data": "not-an-object"}
    p = _payment(gateway_ref="auth1")
    v = gw.verify(p, {"Status": "OK", "Authority": "auth1"})
    assert v.status == "pending"


def test_zarinpal_verify_reports_pending_on_transport_failure():
    """A timeout/network error/unparsable response means we do not know what
    happened -- the charge may already have gone through on Zarinpal's side.
    That must surface as "pending", never as a silent "failed" (which Task 9
    would treat as safe to leave unpaid) and never as an uncaught exception
    (which would abort before payment.status is ever written). Transport is
    stubbed to fail without touching the network."""
    gw = gateways.ZarinpalGateway("merchant-1", sandbox=True)

    def _boom(path, body):
        raise TimeoutError("zarinpal did not respond in time")

    gw._post = _boom
    p = _payment(gateway_ref="auth1")
    v = gw.verify(p, {"Status": "OK", "Authority": "auth1"})
    assert v.status == "pending"


def test_zarinpal_verify_reports_pending_on_unparsable_response():
    """Same contract as the transport-timeout case, but for a response that
    cannot even be parsed as JSON -- still "we don't know", not "failed"."""
    gw = gateways.ZarinpalGateway("merchant-1", sandbox=True)

    def _garbage(path, body):
        raise json.JSONDecodeError("bad json", "not json", 0)

    gw._post = _garbage
    p = _payment(gateway_ref="auth1")
    v = gw.verify(p, {"Status": "OK", "Authority": "auth1"})
    assert v.status == "pending"


def test_zarinpal_verify_reports_pending_on_undecodable_bytes():
    """A truncated multi-byte body or unexpected content-encoding raises
    UnicodeDecodeError out of `res.read().decode()` inside `_post` -- not a
    subclass of json.JSONDecodeError, so it needs its own catch. Same
    contract as every other transport hole: "we don't know", not an
    exception escaping verify() and not "failed"."""
    gw = gateways.ZarinpalGateway("merchant-1", sandbox=True)

    def _undecodable(path, body):
        b"\xff\xfe".decode("utf-8")  # raises UnicodeDecodeError

    gw._post = _undecodable
    p = _payment(gateway_ref="auth1")
    v = gw.verify(p, {"Status": "OK", "Authority": "auth1"})
    assert v.status == "pending"


def test_zarinpal_verify_reports_pending_on_a_bare_list_response():
    """A proxy or WAF can return valid JSON whose TOP level is not an object
    at all -- a bare array or string. `.get("data")` is called on that
    top-level value before the inner isinstance(data, dict) guard is ever
    reached, so this must be caught earlier or it raises AttributeError
    straight out of verify()."""
    gw = gateways.ZarinpalGateway("merchant-1", sandbox=True)
    gw._post = lambda path, body: [1, 2, 3]
    p = _payment(gateway_ref="auth1")
    v = gw.verify(p, {"Status": "OK", "Authority": "auth1"})
    assert v.status == "pending"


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


def test_web_sales_are_closed_while_the_gateway_is_an_unenabled_mock(monkeypatch):
    """The mock grants anything for free: on a real site, web sales close
    instead of giving plans and bamboo away."""
    monkeypatch.setattr(settings, "PAYMENT_GATEWAY", "mock")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", False)
    assert gateways.available_gateways("web") == []
    monkeypatch.setattr(settings, "PAYMENT_GATEWAY", "zarinpal")
    assert gateways.available_gateways("web") == ["zarinpal"]


def test_checkout_refuses_on_the_web_while_sales_are_closed(monkeypatch):
    from backend.app.errors import APIError
    from backend.app.services.billing.billing_service import BillingService
    monkeypatch.setattr(settings, "PAYMENT_GATEWAY", "mock")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", False)

    class _Plan:
        id = "p1"; is_archived = False; is_free = False

    class _Repo:
        def plan_by_id(self, _id):
            return _Plan()

    svc = BillingService.__new__(BillingService)
    svc.repo = _Repo()
    with pytest.raises(APIError):
        svc.checkout("u1", "p1", "web")


def test_store_channels_never_offer_a_web_gateway():
    """Store policy forbids selling digital goods through another route, so this
    filter is a requirement rather than a nicety."""
    assert "zarinpal" not in gateways.available_gateways("bazaar")
    assert "mock" not in gateways.available_gateways("myket")


def test_store_gateways_have_no_start_method():
    """IAP purchases begin on the client; a `start` here would be a lie that
    later shows up as NotImplementedError."""
    assert not hasattr(gateways.StoreBillingGateway, "start")
