#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Payment adapters — two families, one shared destination.

Zarinpal is a web gateway: the server opens a transaction, the learner is
redirected away, comes back to a callback, and the server confirms
server-to-server. Bazaar and Myket are Android in-app billing: the *client*
buys through the store SDK, receives a purchase token, and the server only
adjudicates the receipt. There is no redirect and no callback.

So the shared seam is not `start` — it is what happens afterwards. Both
families produce a `Verdict`, and one `activate()` (Task 9) turns a Verdict
into a subscription. Forcing `start` into a single Protocol would leave a
NotImplementedError sitting in the store adapters, which is the seam telling
you it was cut in the wrong place.
"""
import base64
import json
import logging
import re
import secrets
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional, Protocol, runtime_checkable
from urllib.parse import quote
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

from backend.app.config import settings
from backend.app.models.billing import Payment

log = logging.getLogger("billing")

_ZARINPAL_TIMEOUT = 20


@dataclass
class StartResult:
    gateway_ref: str
    redirect_url: str


@dataclass
class Verdict:
    status: str                 # paid | failed | pending
    amount_rials: int = 0
    gateway_ref: str = ""
    raw: dict = field(default_factory=dict)
    # Store gateways only: when the store says the entitlement ends (naive
    # UTC). The store owns a subscription's clock — it renews it, not us — so
    # this, not the plan's `duration_days`, is what the subscription ends on.
    valid_until: Optional[datetime] = None
    # Why a store receipt was refused, for the caller's error code.
    reason: str = ""
    # Store gateways only, kept on the Payment: when the store says the
    # subscription started, whether it will renew by itself, and its
    # subscription-wide token (stable across renewals).
    initiation_at: Optional[datetime] = None
    auto_renewing: Optional[bool] = None
    linked_token: Optional[str] = None


@runtime_checkable
class RedirectGateway(Protocol):
    name: str
    def start(self, payment: Payment, callback_url: str) -> StartResult: ...
    def verify(self, payment: Payment, params: dict) -> Verdict: ...


@runtime_checkable
class StoreBillingGateway(Protocol):
    """Deliberately has no `start`. See the module docstring.

    `product_id` is the store's own SKU for the plan (`Plan.gateway_skus`):
    the store is asked about that product, so a receipt for a cheaper one
    cannot be passed off as this plan."""
    name: str
    def verify_receipt(self, payment: Payment, purchase_token: str,
                       product_id: str) -> Verdict: ...


class MockGateway:
    """A gateway with no bank behind it, for development and for the suite.

    Its idempotency and amount checks are real on purpose: the tests that prove
    a callback cannot be replayed into a second month run against this class,
    so a convenient mock would prove nothing.
    """
    name = "mock"

    def start(self, payment: Payment, callback_url: str) -> StartResult:
        ref = f"mock-{secrets.token_hex(8)}"
        query = urlencode({"ref": ref, "callback": callback_url,
                           "amount": payment.amount_rials})
        return StartResult(gateway_ref=ref,
                           redirect_url=f"/app/plans/mock-pay?{query}")

    def verify(self, payment: Payment, params: dict) -> Verdict:
        if params.get("result") != "ok":
            return Verdict(status="failed", gateway_ref=payment.gateway_ref or "",
                           raw=dict(params))
        reported = int(params.get("amount", payment.amount_rials))
        if reported != payment.amount_rials:
            log.warning("billing: mock amount mismatch %s != %s",
                        reported, payment.amount_rials)
            return Verdict(status="failed", amount_rials=reported,
                           gateway_ref=payment.gateway_ref or "", raw=dict(params))
        return Verdict(status="paid", amount_rials=reported,
                       gateway_ref=params.get("ref") or payment.gateway_ref or "",
                       raw=dict(params))


class ZarinpalGateway:
    """Zarinpal REST v4.

    UNVERIFIED UNIT — DO NOT CONFIGURE A REAL MERCHANT ID UNTIL THIS IS CHECKED.
    `amount_rials` is stored and sent to Zarinpal as-is (no conversion applied).
    Zarinpal's v4 docs have, at different times, described `amount` in
    `request.json`/`verify.json` as Rial in one version and Toman in another,
    and this implementation was written without network access to confirm
    which is current. If Rial is in fact expected and this sends Toman (or
    vice versa), the result is a silent 10x mismatch: either every real
    payment fails at the bank (amount off by 10x), or — worse — a payment is
    accepted for 1/10th or 10x the intended price, because both `start` and
    `verify` use the same (possibly wrong) constant, so no test that only
    compares this module against itself can catch it. Confirm the current
    unit against live Zarinpal docs and, if a conversion is required, apply it
    here at this boundary (not upstream) before any real ZARINPAL_MERCHANT_ID
    is configured in a non-sandbox environment.

    UNVERIFIED RESPONSE FIELD, same reason: `verify()` reads the charged
    amount back from `data.get("amount", 0)` in the verify.json response, so
    Task 9's `verdict.amount_rials != payment.amount_rials` guard can actually
    do its job (an earlier version of this file echoed the *input* amount
    back instead, which made that comparison `x != x` — structurally always
    False, so the guard could never fire). The key name `"amount"` is itself
    unconfirmed against live docs. If it is wrong, `.get` returns 0, the guard
    then always fires, and every real payment is rejected — fail-safe
    (blocked) rather than fail-open (wrongly accepted), but the real key name
    is still needed before the cross-check does anything useful.

    A transport failure in `verify()` (timeout, network error, undecodable
    response bytes, unparsable JSON, or JSON whose top level or "data" field
    is the wrong shape — a bare list/string instead of an object, which a
    proxy or WAF can produce) returns `Verdict(status="pending")` — never
    `"failed"` and never a raised exception. The charge may already have gone
    through on Zarinpal's side, so "we do not know yet" is the only honest
    answer: it must not read as a decline (Task 9 would then treat the money
    as safely unpaid) and must not abort the caller before `payment.status`
    is written (the row would then stay `pending` forever with no record of
    what happened). `start()`'s failures — including the same unguarded
    `.get("data")` shape assumption `verify()` used to have — are left to
    propagate instead: nothing has been charged before `start()` returns, so
    there is nothing at risk in letting that raise. Task 9's caller around
    `start()` should therefore catch broadly (not just `URLError`/
    `TimeoutError`), since a malformed response there can still surface as a
    plain `AttributeError`.
    """
    name = "zarinpal"

    def __init__(self, merchant_id: str, sandbox: bool = True):
        if not merchant_id:
            raise RuntimeError("zarinpal: ZARINPAL_MERCHANT_ID is not configured")
        if not sandbox:
            log.warning(
                "billing: ZarinpalGateway starting in LIVE mode (sandbox=False) "
                "with an UNVERIFIED amount unit and an unverified verify.json "
                "amount field name -- see the UNVERIFIED UNIT / UNVERIFIED "
                "RESPONSE FIELD notes on this class and confirm both against "
                "current Zarinpal docs before real money moves.")
        self.merchant_id = merchant_id
        host = "sandbox.zarinpal.com" if sandbox else "payment.zarinpal.com"
        self.api = f"https://{host}/pg/v4/payment"
        self.startpay = f"https://{host}/pg/StartPay"

    def _post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(
            f"{self.api}/{path}", method="POST",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=_ZARINPAL_TIMEOUT) as res:
            return json.loads(res.read().decode())

    def start(self, payment: Payment, callback_url: str) -> StartResult:
        # See the UNVERIFIED UNIT note in the class docstring: `amount` below
        # is payment.amount_rials, unconverted.
        body = {"merchant_id": self.merchant_id, "amount": payment.amount_rials,
                "callback_url": callback_url, "description": "اشتراک پاندرابات"}
        data = self._post("request.json", body).get("data") or {}
        authority = data.get("authority")
        if not authority:
            raise RuntimeError(f"zarinpal: no authority in response: {data}")
        return StartResult(gateway_ref=authority,
                           redirect_url=f"{self.startpay}/{authority}")

    def verify(self, payment: Payment, params: dict) -> Verdict:
        # The query string is never proof — it only tells us which transaction
        # to ask the gateway about.
        if params.get("Status") != "OK":
            return Verdict(status="failed", gateway_ref=payment.gateway_ref or "",
                           raw=dict(params))
        # See the UNVERIFIED UNIT note in the class docstring: `amount` below
        # is payment.amount_rials, unconverted.
        body = {"merchant_id": self.merchant_id, "amount": payment.amount_rials,
                "authority": payment.gateway_ref}
        try:
            # HTTPError is a subclass of URLError; both are listed anyway,
            # deliberately, so the exception this guards against is legible
            # at the call site without following the class hierarchy.
            # UnicodeDecodeError is not a subclass of json.JSONDecodeError --
            # it comes from `res.read().decode()` inside `_post`, before JSON
            # parsing is even attempted (a truncated multi-byte body or an
            # unexpected content-encoding) -- so it needs its own entry here.
            top = self._post("verify.json", body)
        except (URLError, HTTPError, TimeoutError, UnicodeDecodeError,
                json.JSONDecodeError) as exc:
            # We could not reach Zarinpal, or could not parse what it sent
            # back. That is NOT the gateway saying no -- the charge may well
            # have succeeded on its side and we simply don't know yet. See
            # the "pending" paragraph in the class docstring for why this
            # must never become "failed" or an uncaught exception here.
            log.warning("billing: zarinpal verify transport failure: %s", exc)
            return Verdict(status="pending", gateway_ref=payment.gateway_ref or "",
                           raw={"error": str(exc)})
        if not isinstance(top, dict):
            # Valid JSON, but the TOP level isn't an object at all -- a proxy
            # or WAF can hand back a bare array or string. `.get("data")`
            # below would raise AttributeError on that before the inner
            # shape is even reached, so this has to be checked first.
            log.warning("billing: zarinpal verify returned a non-dict "
                        "top-level response: %r", top)
            return Verdict(status="pending", gateway_ref=payment.gateway_ref or "",
                           raw={"error": "unexpected verify.json top-level shape"})
        data = top.get("data") or {}
        if not isinstance(data, dict):
            # Valid JSON, top level is an object, but "data" itself is the
            # wrong shape (e.g. a string or a list). Without this guard,
            # `.get("code")` below raises AttributeError, which is exactly
            # the "exception escapes verify()" failure mode this method
            # exists to prevent.
            log.warning("billing: zarinpal verify returned non-dict data: %r", data)
            return Verdict(status="pending", gateway_ref=payment.gateway_ref or "",
                           raw={"error": "unexpected verify.json data shape"})
        code = data.get("code")
        # 100 = verified, 101 = already verified. Both mean paid; 101 is exactly
        # the replayed callback we must not turn into a second month.
        if code not in (100, 101):
            return Verdict(status="failed", gateway_ref=payment.gateway_ref or "",
                           raw=data)
        # See the UNVERIFIED RESPONSE FIELD note in the class docstring: this
        # must be what Zarinpal reports it charged, not what we asked for --
        # echoing our own input here would make Task 9's amount cross-check
        # compare a value against itself and it could never fail.
        reported = data.get("amount", 0)
        return Verdict(status="paid", amount_rials=reported,
                       gateway_ref=payment.gateway_ref or "", raw=data)


STORE_GATEWAYS = frozenset({"bazaar", "myket"})
STORE_CHANNELS = STORE_GATEWAYS

_BAZAAR_API = "https://pardakht.cafebazaar.ir/devapi/v2/api"
_MYKET_API = "https://developer.myket.ir/api/partners"

# The shape the Android app's purchase link accepts (PurchaseLink.isIdentifier).
# The single source: the admin panel validates SKUs with this same pattern.
STORE_SKU_SHAPE = re.compile(r"[A-Za-z0-9._:-]{1,128}")

# SKUs that are never a paid plan. `trial_subscription` is Bazaar's own free
# trial: a receipt for it must never become a paid plan.
NON_PLAN_SKUS = frozenset({"trial_subscription"})

_INAPP_KIND = "androidpublisher#inappPurchase"

# A bamboo pack's store product, e.g. Bazaar's `bamboo20`, `bamboo100` and
# `bamboo300` (ids fixed in the store console). Packs are consumable one-off
# products, so they can never collide with a plan SKU (`is_store_plan_sku` refuses this
# prefix), and
# the prefix is the whole rule for telling one from the other — the Android
# app holds the same rule in StoreCatalog.isConsumable.
BAMBOO_SKU_PREFIX = "bamboo"


def is_bamboo_sku(sku: str) -> bool:
    return (isinstance(sku, str) and sku.startswith(BAMBOO_SKU_PREFIX)
            and len(sku) > len(BAMBOO_SKU_PREFIX))


def is_store_plan_sku(store: str, sku: Optional[str]) -> bool:
    """A plan SKU this store may sell. Plan SKUs are data (`Plan.gateway_skus`),
    so the rule is a shape, not a list: the app's identifier shape, not a
    bamboo SKU (the whole `bamboo` prefix is reserved for packs: the app would
    buy and consume it as one) and not on the
    denylist (`trial_subscription`)."""
    return (store in STORE_GATEWAYS and isinstance(sku, str)
            and STORE_SKU_SHAPE.fullmatch(sku) is not None
            and not sku.startswith(BAMBOO_SKU_PREFIX) and sku not in NON_PLAN_SKUS)


_SUBSCRIPTION_KIND = "androidpublisher#subscriptionPurchase"

# (status code, parsed JSON body or {}). Injectable so the adapter's decisions
# are tested against the documented responses without a network.
HttpGet = Callable[[str, dict, int], tuple[int, dict]]
HttpPost = Callable[[str, dict, dict, int], tuple[int, dict]]


def _http_get(url: str, headers: dict, timeout: int) -> tuple[int, dict]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, body = response.status, response.read()
    except HTTPError as exc:
        status, body = exc.code, exc.read()
    try:
        parsed = json.loads(body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {}


def _http_post(url: str, headers: dict, payload: dict,
               timeout: int) -> tuple[int, dict]:
    request = urllib.request.Request(
        url, method="POST", data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, body = response.status, response.read()
    except HTTPError as exc:
        status, body = exc.code, exc.read()
    try:
        parsed = json.loads(body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {}


def _ms_to_naive_utc(value) -> datetime:
    return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).replace(tzinfo=None)


class BazaarGateway:
    """Cafe Bazaar subscriptions, checked against Bazaar's developer API.
    Bamboo packs (SKU prefix bamboo, e.g. bamboo20) are consumables and go to _verify_inapp.

    The purchase itself happens in the Android app (Poolakey); the app then
    posts the purchase token here, and this adapter asks Bazaar whether it is
    real.

    * AUTH is the Pishkhan API token, sent in the
      `CAFEBAZAAR-PISHKHAN-API-SECRET` header. It is never logged or put in an
      error. (Not the dynamic-discount JWT; that key is unrelated.)
    * ENDPOINT is `applications/<package>/subscriptions/<product_id>/purchases/
      <token>`. NOT YET CHECKED ON A REAL DEVICE: whether this accepts the token
      Poolakey returns for a subscription that has since *renewed* (rather than
      only the initial one). If it answers `not_found` for such a token, the
      learner's restore fails closed (nothing is credited) and the endpoint
      choice should be revisited.
    * A 200 IS NOT PROOF. The body must say `kind ==
      androidpublisher#subscriptionPurchase` and its `validUntilTimestampMsec`
      must be in the future. Only `404 / error == "not_found"` means "no such
      purchase"; any other failure (bad secret, 5xx, the network) is our
      problem, not the learner's, and comes back `pending` so nothing is
      written off.
    * IDEMPOTENCY: `linkedSubscriptionToken` (one value per subscription,
      kept across renewals) becomes the Payment's `gateway_ref`; without one
      the purchase token's hash does (see BillingService).
    """
    name = "bazaar"

    def __init__(self, package_name: str, api_secret: str, timeout: int = 15,
                 http_get: Optional[HttpGet] = None,
                 now: Optional[Callable[[], datetime]] = None,
                 api_base: str = _BAZAAR_API):
        if not api_secret:
            raise RuntimeError("billing: the Cafe Bazaar API secret is empty")
        self._package = package_name
        self._secret = api_secret
        self._timeout = timeout
        self._base = api_base.rstrip("/")
        self._get = http_get or _http_get
        self._now = now or (lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    def _verify_inapp(self, payment: Payment, purchase_token: str,
                      product_id: str) -> Verdict:
        """A bamboo pack: a consumable one-off product, checked on Bazaar's
        in-app purchase endpoint with the same Pishkhan header.

        `consumptionState` decides nothing. Our verify runs BEFORE the app
        consumes (the app consumes only after a 2xx), and Bazaar's own docs
        define its 0/1 the opposite way round from Google's — so it is kept
        in `raw` for the record and never read. `purchaseState` is: 0 paid,
        1 refunded. Idempotency is the purchase token's hash (BillingService),
        so the verdict carries no `gateway_ref`.
        """
        url = (f"{self._base}/validate/{quote(self._package, safe='')}"
               f"/inapp/{quote(product_id, safe='')}"
               f"/purchases/{quote(purchase_token, safe='')}/")
        try:
            status, body = self._get(
                url, {"CAFEBAZAAR-PISHKHAN-API-SECRET": self._secret}, self._timeout)
        except (URLError, TimeoutError, OSError) as exc:
            log.warning("billing: bazaar unreachable for payment %s: %s",
                        payment.id, type(exc).__name__)
            return Verdict(status="pending", raw={"error": type(exc).__name__},
                           reason="unreachable")
        if status == 404 and body.get("error") == "not_found":
            return Verdict(status="failed", raw=_safe_raw(body), reason="not_found")
        if status != 200:
            log.error("billing: bazaar answered %s for payment %s (error=%s)",
                      status, payment.id, body.get("error"))
            return Verdict(status="pending",
                           raw={"status": status, "error": body.get("error")},
                           reason="bazaar_error")
        if body.get("kind") != _INAPP_KIND:
            return Verdict(status="failed", raw=_safe_raw(body), reason="unexpected_kind")
        try:
            state = int(body["purchaseState"])
        except (KeyError, TypeError, ValueError):
            return Verdict(status="pending", raw=_safe_raw(body), reason="bazaar_error")
        if state != 0:
            return Verdict(status="failed", raw=_safe_raw(body),
                           reason=f"purchase_state_{state}")
        return Verdict(status="paid", raw=_safe_raw(body))

    def verify_receipt(self, payment: Payment, purchase_token: str,
                       product_id: str) -> Verdict:
        if is_bamboo_sku(product_id):
            return self._verify_inapp(payment, purchase_token, product_id)
        if not is_store_plan_sku("bazaar", product_id):
            return Verdict(status="failed", reason="unsupported_product")
        url = (f"{self._base}/applications/{quote(self._package, safe='')}"
               f"/subscriptions/{quote(product_id, safe='')}"
               f"/purchases/{quote(purchase_token, safe='')}")
        try:
            status, body = self._get(
                url, {"CAFEBAZAAR-PISHKHAN-API-SECRET": self._secret}, self._timeout)
        except (URLError, TimeoutError, OSError) as exc:
            # The URL carries the purchase token, so only the error class is logged.
            log.warning("billing: bazaar unreachable for payment %s: %s",
                        payment.id, type(exc).__name__)
            return Verdict(status="pending", raw={"error": type(exc).__name__},
                           reason="unreachable")

        if status == 404 and body.get("error") == "not_found":
            return Verdict(status="failed", raw=_safe_raw(body), reason="not_found")
        if status != 200:
            log.error("billing: bazaar answered %s for payment %s (error=%s)",
                      status, payment.id, body.get("error"))
            return Verdict(status="pending",
                           raw={"status": status, "error": body.get("error")},
                           reason="bazaar_error")

        if body.get("kind") != _SUBSCRIPTION_KIND:
            return Verdict(status="failed", raw=_safe_raw(body), reason="unexpected_kind")
        try:
            valid_until = _ms_to_naive_utc(body["validUntilTimestampMsec"])
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            return Verdict(status="pending", raw=_safe_raw(body), reason="bazaar_error")
        try:
            initiation = (_ms_to_naive_utc(body["initiationTimestampMsec"])
                          if body.get("initiationTimestampMsec") is not None else None)
        except (TypeError, ValueError, OverflowError, OSError):
            initiation = None
        auto = body.get("autoRenewing")
        linked = body.get("linkedSubscriptionToken") or None
        common = dict(raw=_safe_raw(body), valid_until=valid_until,
                      initiation_at=initiation,
                      auto_renewing=auto if isinstance(auto, bool) else None,
                      linked_token=str(linked) if linked else None)
        if valid_until <= self._now():
            return Verdict(status="failed", reason="expired", **common)
        return Verdict(status="paid", gateway_ref=str(linked or ""), **common)


class MyketGateway:
    """Myket consumables, verified server-to-server before app consumption."""
    name = "myket"

    def __init__(self, package_name: str, access_token: str, timeout: int = 15,
                 http_post: Optional[HttpPost] = None,
                 api_base: str = _MYKET_API):
        if not access_token:
            raise RuntimeError("billing: the Myket access token is empty")
        self._package = package_name
        self._token = access_token
        self._timeout = timeout
        self._post = http_post or _http_post
        self._base = api_base.rstrip("/")

    def verify_receipt(self, payment: Payment, purchase_token: str,
                       product_id: str) -> Verdict:
        if not (is_store_plan_sku("myket", product_id) or is_bamboo_sku(product_id)):
            return Verdict(status="failed", reason="unsupported_product")
        url = (f"{self._base}/applications/{quote(self._package, safe='')}"
               f"/purchases/products/{quote(product_id, safe='')}/verify")
        try:
            status, body = self._post(
                url,
                {"X-Access-Token": self._token, "Content-Type": "application/json"},
                {"tokenId": purchase_token},
                self._timeout,
            )
        except (URLError, TimeoutError, OSError) as exc:
            # Neither the credential nor purchase token may reach a log line.
            log.warning("billing: myket unreachable for payment %s: %s",
                        payment.id, type(exc).__name__)
            return Verdict(status="pending", raw={"error": type(exc).__name__},
                           reason="unreachable")

        if status == 404:
            return Verdict(status="failed", raw=_safe_raw(body), reason="not_found")
        if status != 200:
            log.error("billing: myket answered %s for payment %s", status, payment.id)
            return Verdict(status="pending", raw={"status": status},
                           reason="myket_error")
        try:
            state = int(body["purchaseState"])
        except (KeyError, TypeError, ValueError):
            return Verdict(status="pending", raw=_safe_raw(body),
                           reason="myket_error")
        if state != 0:
            return Verdict(status="failed", raw=_safe_raw(body),
                           reason=f"purchase_state_{state}")
        return Verdict(status="paid", raw=_safe_raw(body))


def _safe_raw(body: dict) -> dict:
    """The provider response as kept on the Payment: both token fields are
    stripped, since a stored purchase token is a credential for that
    subscription."""
    return {k: v for k, v in body.items()
            if k not in ("linkedSubscriptionToken", "purchaseToken",
                         "purchase_token", "tokenId")}


def verify_purchase_signature(public_key_b64: str, signed_data: str,
                              signature_b64: str) -> bool:
    """SHA1withRSA check used by both Poolakey and Myket Billing Client."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    try:
        key = serialization.load_der_public_key(base64.b64decode(public_key_b64))
        key.verify(base64.b64decode(signature_b64), signed_data.encode("utf-8"),
                   padding.PKCS1v15(), hashes.SHA1())
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


verify_bazaar_signature = verify_purchase_signature


def get_store_gateway(name: str) -> StoreBillingGateway:
    if name == "bazaar":
        return BazaarGateway(settings.BAZAAR_PACKAGE_NAME, settings.BAZAAR_API_SECRET,
                             settings.BAZAAR_TIMEOUT_SECONDS,
                             api_base=settings.CAFEBAZAAR_API_BASE_URL or _BAZAAR_API)
    if name == "myket":
        return MyketGateway(settings.MYKET_PACKAGE_NAME, settings.MYKET_ACCESS_TOKEN,
                            settings.MYKET_TIMEOUT_SECONDS,
                            api_base=settings.MYKET_API_BASE_URL or _MYKET_API)
    raise RuntimeError(f"billing: unknown store gateway {name!r}")


def get_redirect_gateway(name: str) -> RedirectGateway:
    if name == "mock":
        # Closed at the callback too, not only at checkout: the mock believes
        # whatever the query string says, so a mock order left pending from
        # before it was switched off must not be completable with `?result=ok`.
        if not settings.PAYMENT_MOCK_ENABLED:
            raise RuntimeError("billing: the mock gateway is disabled")
        return MockGateway()
    if name == "zarinpal":
        return ZarinpalGateway(settings.ZARINPAL_MERCHANT_ID,
                               settings.ZARINPAL_SANDBOX)
    raise RuntimeError(f"billing: unknown gateway {name!r}")


def available_gateways(channel: str) -> list[str]:
    """Which gateways a client on `channel` may use.

    A browser cannot do in-app billing, and the stores forbid selling digital
    goods through any other route from inside their app — so this is a policy
    filter, not a convenience.
    """
    if channel == "bazaar":
        # Closed until the server can actually verify a Bazaar receipt.
        return ["bazaar"] if settings.BAZAAR_API_SECRET else []
    if channel == "myket":
        return ["myket"] if settings.MYKET_ACCESS_TOKEN else []
    if settings.PAYMENT_GATEWAY == "mock" and not settings.PAYMENT_MOCK_ENABLED:
        # A free "payment" on a public site is not a sale; stay closed.
        return []
    return [settings.PAYMENT_GATEWAY]
