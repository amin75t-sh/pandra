#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The device claim's recipe, which the Android app shares byte for byte."""
from backend.app.services.push import claims

INSTALL_ID = "3f1c2d4e-0000-4000-8000-000000000001"
ISSUED_AT = 1_790_000_000


def test_matches_the_android_apps_recipe():
    """DeviceClaimTest.kt asserts this exact string. If one side changes the
    recipe, one of the two fails — otherwise no phone could ever be bound."""
    assert claims.sign("test-secret", INSTALL_ID, ISSUED_AT) == (
        "v1.3f1c2d4e-0000-4000-8000-000000000001.1790000000."
        "a88c66ee22ee24bfd781963297a7dad798a0863e78d973feb1946b6148b6a3e6")


def test_a_fresh_claim_signed_with_the_right_secret_is_valid():
    parsed = claims.parse(claims.sign("s", INSTALL_ID, ISSUED_AT))
    assert parsed is not None and parsed.install_id == INSTALL_ID
    assert claims.is_valid(parsed, "s", now=ISSUED_AT + 60, max_age=3600)


def test_the_wrong_secret_is_refused():
    parsed = claims.parse(claims.sign("s", INSTALL_ID, ISSUED_AT))
    assert not claims.is_valid(parsed, "not-s", now=ISSUED_AT, max_age=3600)


def test_a_claim_pointed_at_another_install_is_refused():
    """Swapping the install id while keeping the signature is the forgery the
    signature exists to stop."""
    good = claims.sign("s", INSTALL_ID, ISSUED_AT)
    forged = good.replace(INSTALL_ID, "3f1c2d4e-0000-4000-8000-000000000002")
    assert not claims.is_valid(claims.parse(forged), "s", now=ISSUED_AT, max_age=3600)


def test_an_old_claim_is_refused():
    parsed = claims.parse(claims.sign("s", INSTALL_ID, ISSUED_AT))
    assert not claims.is_valid(parsed, "s", now=ISSUED_AT + 3601, max_age=3600)


def test_a_phone_clock_running_ahead_is_tolerated_within_the_window():
    """`issued_at` is the phone's clock; one set hours ahead is common."""
    parsed = claims.parse(claims.sign("s", INSTALL_ID, ISSUED_AT))
    assert claims.is_valid(parsed, "s", now=ISSUED_AT - 3 * 3600, max_age=86400)


def test_malformed_claims_do_not_parse():
    for raw in ("", "v1", "v2.id.1.sig", f"v1.{INSTALL_ID}.soon.{'a' * 64}",
                f"v1.{INSTALL_ID}.1.short", "x" * 300):
        assert claims.parse(raw) is None, raw
