#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Purchase → verdict → subscription.

`activate` is the one place a Verdict becomes access, which is why both gateway
families converge here rather than on how a purchase begins.
"""
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.errors import APIError, bad_request, conflict, not_found
from backend.app.models.billing import Payment, Plan, Subscription
import backend.app.models.referral  # noqa: F401  table the referral hook reads
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import discounts, gateways
from backend.app.services.billing.credit_service import CreditService

log = logging.getLogger("billing")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# How long a pending store order is reused by a repeated checkout.
_OPEN_ORDER_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class OrderInfo:
    """What an order buys: the product the app should launch, whether it
    consumes it, and — for a discounted Bazaar order — the signed price the
    store should charge and the price it stands for."""
    sku: str
    consumable: bool
    price_rials: Optional[int] = None
    dynamic_price_token: Optional[str] = None


@dataclass(frozen=True)
class _Applied:
    """The verdict of `_resolve_discount`: what the code takes off and what the
    learner is left to pay for this order."""
    code_id: str
    discount_rials: int
    price_rials: int


def _token_hash(purchase_token: str) -> str:
    return hashlib.sha256(purchase_token.encode("utf-8")).hexdigest()


class BillingService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = BillingRepository(db)

    def _callback_url(self, gateway: str) -> str:
        base = settings.PAYMENT_CALLBACK_BASE_URL or settings.PUBLIC_BASE_URL
        return f"{base.rstrip('/')}/api/app/billing/callback/{gateway}"

    def checkout(self, user_id: str, plan_id: str, channel: str,
                 discount_code: Optional[str] = None) -> tuple[Payment, str]:
        plan = self.repo.plan_by_id(plan_id)
        if plan is None:
            raise not_found("PLAN_NOT_FOUND", "این پلن پیدا نشد.")
        if plan.is_archived or plan.is_free:
            raise bad_request("این پلن قابل خریداری نیست.")
        allowed = gateways.available_gateways(channel)
        if not allowed:
            raise bad_request("پرداخت از این نسخه فعلاً در دسترس نیست.")
        name = allowed[0]
        if discount_code and name != "bazaar":
            # A code is only ever honoured by Bazaar; on the web/mock redirect
            # path it would otherwise be silently ignored after the learner
            # believed it applied.
            raise APIError(400, "DISCOUNT_WRONG_CHANNEL",
                           "کد تخفیف فقط در اپ بازار کار می‌کند.")
        if name in gateways.STORE_GATEWAYS:
            sku = (plan.gateway_skus or {}).get(name)
            if sku and not gateways.is_store_plan_sku(name, sku):
                # Refused before money moves: the app would buy a bamboo SKU
                # as a pack, and this plan's receipt could only be refused.
                raise bad_request("این پلن در این فروشگاه قابل خریداری نیست.")
            return self._store_checkout(
                user_id, channel, name, sku=sku,
                missing="این پلن در این فروشگاه فروخته نمی‌شود.",
                base_amount_rials=plan.price_rials,
                discount_code=discount_code,
                plan_id=plan.id)

        return self._redirect_checkout(
            name, user_id=user_id, plan_id=plan.id, channel=channel,
            # snapshot: editing the plan later must not rewrite what this
            # learner was asked to pay
            amount_rials=plan.price_rials)

    def checkout_pack(self, user_id: str, pack_id: str, channel: str,
                      discount_code: Optional[str] = None) -> tuple[Payment, str]:
        pack = self.repo.credit_pack_by_id(pack_id)
        if pack is None or pack.is_archived:
            raise not_found("CREDIT_PACK_NOT_FOUND", "این بستهٔ بامبو پیدا نشد.")
        allowed = gateways.available_gateways(channel)
        if not allowed:
            raise bad_request("پرداخت از این نسخه فعلاً در دسترس نیست.")
        name = allowed[0]
        if discount_code and name != "bazaar":
            raise APIError(400, "DISCOUNT_WRONG_CHANNEL",
                           "کد تخفیف فقط در اپ بازار کار می‌کند.")
        if name in gateways.STORE_GATEWAYS:
            sku = (pack.gateway_skus or {}).get(name)
            if sku and not gateways.is_bamboo_sku(sku):
                # The store would sell it as something else (a plan SKU), and
                # its receipt could only be refused after the charge.
                raise bad_request("این بستهٔ بامبو در این فروشگاه فروخته نمی‌شود.")
            return self._store_checkout(
                user_id, channel, name, sku=sku,
                missing="این بستهٔ بامبو در این فروشگاه فروخته نمی‌شود.",
                base_amount_rials=pack.price_rials,
                discount_code=discount_code,
                credit_pack_id=pack.id, credits=pack.credits)
        return self._redirect_checkout(
            name, user_id=user_id, credit_pack_id=pack.id, channel=channel,
            # Both snapshotted: what this order costs and what it delivers.
            amount_rials=pack.price_rials, credits=pack.credits)

    def order_purchase(self, order: str, store: str, supports: str = "") -> OrderInfo:
        """What a pending store order buys, or one uniform 404 — whichever
        check fails, the answer does not say which.

        A discounted Bazaar order also gets a signed dynamic-price token, but
        only for a client that says `supports=dynamic_price`: a client without
        it cannot apply the discount, and letting it start the purchase at the
        full price would charge the learner more than the code promised. Its
        absence, then, is a refusal like every other one rather than a plain
        answer at list price.
        """
        gone = not_found("ORDER_NOT_FOUND", "این سفارش پیدا نشد.")
        if (store not in gateways.STORE_GATEWAYS
                or not isinstance(order, str)
                or not gateways.STORE_SKU_SHAPE.fullmatch(order)):
            raise gone
        payment = self.repo.payment_by_id(order)
        if payment is None or payment.gateway != store:
            raise gone
        if payment.status not in ("pending", "paid"):
            raise gone
        if payment.credit_pack_id:
            pack = self.repo.credit_pack_by_id(payment.credit_pack_id)
            sku = (pack.gateway_skus or {}).get(store) if pack else None
            if not (gateways.is_bamboo_sku(sku)
                    and gateways.STORE_SKU_SHAPE.fullmatch(sku)):
                raise gone
        else:
            plan = self.repo.plan_by_id(payment.plan_id) if payment.plan_id else None
            sku = (plan.gateway_skus or {}).get(store) if plan else None
            if not gateways.is_store_plan_sku(store, sku):
                raise gone
        if payment.status == "paid":
            # The verify response may have been lost after the commit: say so
            # (to the holder of the order id) instead of "not found".
            raise conflict("ORDER_ALREADY_PAID", "این خرید قبلاً ثبت شده است.")

        consumable = bool(payment.credit_pack_id) or store == "myket"
        if not payment.discount_code_id:
            return OrderInfo(sku=sku, consumable=consumable,
                             price_rials=payment.amount_rials)

        # Fail closed: without the feature or the signing key there is no way
        # to hand Bazaar the discounted price, and answering as if the order
        # were plain would open the purchase at the full price.
        if not settings.DISCOUNT_CODES_ENABLED or not settings.BAZAAR_DISCOUNT_KEY:
            raise APIError(503, "DISCOUNT_PRICE_UNAVAILABLE",
                           "تأیید تخفیف موقتاً امکان‌پذیر نیست.")
        if supports != "dynamic_price":
            raise gone
        now = _now()
        if payment.created_at < now - timedelta(seconds=settings.DISCOUNT_ORDER_TTL_SECONDS):
            raise gone
        code = self.repo.discount_code_by_id(payment.discount_code_id)
        if (code is None or not code.is_active
                or discounts.window_state(code.valid_from, code.valid_to, now) != "open"):
            raise gone
        token = discounts.build_dynamic_price_token(
            price_rials=payment.amount_rials, sku=sku,
            package_name=settings.BAZAAR_PACKAGE_NAME, key=settings.BAZAAR_DISCOUNT_KEY,
            nonce=payment.id, ttl_seconds=settings.BAZAAR_DISCOUNT_TOKEN_TTL_SECONDS,
            now=now)
        return OrderInfo(sku=sku, consumable=consumable,
                         price_rials=payment.amount_rials, dynamic_price_token=token)

    def _redirect_checkout(self, name: str, **fields) -> tuple[Payment, str]:
        """Open a pending Payment at a redirect gateway and hand back where to
        send the learner. Shared by plan and bamboo checkouts; `fields` is
        what the Payment buys (plan_id, or credit_pack_id + credits) and its
        snapshot `amount_rials`."""
        # `available_gateways` is only a channel policy filter (browser vs.
        # store); it says nothing about whether `name` is actually usable —
        # Zarinpal fails closed here (RuntimeError) when its merchant id is
        # unset, a plausible partial misconfiguration. Resolve the gateway
        # BEFORE writing any row, so that failure never strands a `pending`
        # Payment with no `gateway_ref` and no way forward.
        try:
            gw = gateways.get_redirect_gateway(name)
        except Exception as exc:
            log.error("billing: gateway %r unavailable at checkout: %s", name, exc)
            raise APIError(503, "PAYMENT_GATEWAY_UNAVAILABLE",
                           "درگاه پرداخت موقتاً در دسترس نیست. لطفاً بعداً دوباره تلاش کنید.")

        payment = Payment(gateway=name, status="pending", **fields)
        self.db.add(payment)
        self.db.commit()
        self.db.refresh(payment)

        # `start()` can still fail broadly once the row exists — Zarinpal's
        # `start()` has the same unguarded `.get("data")` shape assumption its
        # `verify()` used to have, left deliberately propagating, so this can
        # surface as a plain AttributeError, not just a network error. Catch
        # broadly, not just URLError/TimeoutError. Nothing has been charged
        # yet, so the failure is safe to report, but the row must not be left
        # `pending` behind a redirect that will never exist: mark it `failed`
        # and keep it — Payment rows are financial records and are never
        # deleted, so the row still serves as the audit trail of the attempt.
        try:
            started = gw.start(payment, self._callback_url(name))
        except Exception as exc:
            log.error("billing: gateway %r start failed for payment %s: %s",
                      name, payment.id, exc)
            payment.status = "failed"
            payment.raw = {"error": str(exc)}
            self.db.commit()
            raise APIError(503, "PAYMENT_GATEWAY_UNAVAILABLE",
                           "شروع پرداخت با خطا مواجه شد. لطفاً دوباره تلاش کنید.")

        payment.gateway_ref = started.gateway_ref
        self.db.commit()
        return payment, started.redirect_url

    def _store_checkout(self, user_id: str, channel: str, name: str, *, sku: Optional[str],
                        missing: str, base_amount_rials: int,
                        discount_code: Optional[str] = None,
                        **fields) -> tuple[Payment, str]:
        """A store purchase has no redirect: the app buys through the store's
        SDK. What the caller gets back instead is the link that opens the
        app's purchase screen, `pandra://purchase?sku=…&order=…`.

        The pending Payment's id is the `order`: the only thing that later says
        whose purchase this is, since the app that verifies it has no session.
        A uuid4, so it cannot be guessed — the verify endpoint takes no bearer
        token and relies on exactly that. `fields` is what the order buys
        (plan_id, or credit_pack_id + credits).

        `base_amount_rials` is the list price the discount is computed from;
        the Payment keeps the final price either way (the store console owns
        what it actually charges, except that Bazaar's dynamic-price token is
        built from `amount_rials`).
        """
        if not sku:
            raise bad_request(missing)
        if discount_code and (not settings.DISCOUNT_CODES_ENABLED
                              or not settings.BAZAAR_DISCOUNT_KEY):
            raise APIError(400, "DISCOUNT_UNAVAILABLE", "کد تخفیف فعلاً در دسترس نیست.")
        code = None
        if discount_code:
            code = self.repo.discount_code_by_code(discounts.normalize_code(discount_code))
            if code is None:
                raise APIError(400, "DISCOUNT_CODE_UNKNOWN", "این کد معتبر نیست.")
        # A discounted order lives only as long as its reservation; a plain
        # one keeps the existing 24h reuse window.
        window = (timedelta(seconds=settings.DISCOUNT_ORDER_TTL_SECONDS)
                  if code else _OPEN_ORDER_WINDOW)
        # Idempotent: tapping "buy" twice (or retrying after a dropped
        # response) hands back the same pending order, not a second one. The
        # code is part of the key, so a plain order is never reused as one.
        payment = self.repo.open_store_payment(
            user_id, name, channel, _now() - window,
            plan_id=fields.get("plan_id"), credit_pack_id=fields.get("credit_pack_id"),
            discount_code_id=code.id if code else None)
        if payment is None:
            applied = None
            if code is not None:
                applied = self._resolve_discount(
                    code, user_id,
                    plan_id=fields.get("plan_id"),
                    credit_pack_id=fields.get("credit_pack_id"),
                    price_rials=base_amount_rials, channel=channel)
            payment = Payment(user_id=user_id, gateway=name, channel=channel, status="pending",
                              amount_rials=applied.price_rials if applied else base_amount_rials,
                              discount_code_id=applied.code_id if applied else None,
                              discount_amount_rials=applied.discount_rials if applied else None,
                              **fields)
            self.db.add(payment)
            # Flush, don't commit: the reservation below belongs to this same
            # transaction as the order it reserves a slot for.
            self.db.flush()
            if applied is not None:
                self.repo.add_redemption(code_id=applied.code_id, user_id=user_id,
                                          payment_id=payment.id,
                                          amount_rials=applied.discount_rials)
            self.db.commit()
            self.db.refresh(payment)
        link = f"pandra://purchase?sku={quote(sku, safe='')}&order={payment.id}"
        return payment, link

    def validate_discount(self, user_id: str, *, code: str,
                          plan_id: Optional[str], credit_pack_id: Optional[str],
                          channel: str) -> dict:
        """Preview what a code does for this purchase, without writing anything.

        Learner-facing refusals are answered inline (`valid: false`), not as
        errors, so the checkout screen can explain them; `_resolve_discount` is
        reused as-is so the preview agrees with what checkout would actually
        charge, including every cap and window.
        """
        normalized = discounts.normalize_code(code)
        if not settings.DISCOUNT_CODES_ENABLED or not settings.BAZAAR_DISCOUNT_KEY:
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": 0, "message": "کد تخفیف فعلاً در دسترس نیست."}
        if channel != "bazaar":
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": 0,
                    "message": "کد تخفیف فقط در اپ بازار کار می‌کند."}
        row = self.repo.discount_code_by_code(normalized)
        if row is None:
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": 0, "message": "این کد معتبر نیست."}
        if plan_id is not None:
            plan = self.repo.plan_by_id(plan_id)
            if plan is None or plan.is_archived or plan.is_free:
                raise not_found("PLAN_NOT_FOUND", "این پلن پیدا نشد.")
            price = plan.price_rials
        else:
            pack = self.repo.credit_pack_by_id(credit_pack_id)
            if pack is None or pack.is_archived:
                raise not_found("CREDIT_PACK_NOT_FOUND", "این بستهٔ بامبو پیدا نشد.")
            price = pack.price_rials
        # The pending-order shortcut below reports the order's stored price,
        # so it must not outlive the code's own usability: otherwise a learner
        # whose order still waits would see the discount "applied", buy, and
        # have `order_purchase` refuse it — a misleading preview and a dead
        # end. Answer with the list price, exactly as `_resolve_discount` would.
        if not row.is_active:
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": price,
                    "message": "این کد غیرفعال شده است."}
        state = discounts.window_state(row.valid_from, row.valid_to, _now())
        if state == "not_started":
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": price,
                    "message": "این کد هنوز فعال نشده است."}
        if state == "expired":
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": price,
                    "message": "این کد منقضی شده است."}
        if row.user_id is not None and row.user_id != user_id:
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": price,
                    "message": "این کد برای حساب شما نیست."}
        # A preview must agree with checkout: an order already waiting on this
        # exact item+code is reused by checkout, so report its stored price
        # rather than counting that reservation against the learner's limit.
        existing = self.repo.open_store_payment(
            user_id, "bazaar", channel,
            _now() - timedelta(seconds=settings.DISCOUNT_ORDER_TTL_SECONDS),
            plan_id=plan_id, credit_pack_id=credit_pack_id,
            discount_code_id=row.id)
        if existing is not None and existing.discount_amount_rials is not None:
            return {"valid": True, "code": normalized,
                    "discount_rials": existing.discount_amount_rials,
                    "final_price_rials": existing.amount_rials, "message": None}
        try:
            applied = self._resolve_discount(
                row, user_id, plan_id=plan_id, credit_pack_id=credit_pack_id,
                price_rials=price, channel=channel)
        except APIError as exc:
            if exc.status_code != 400:
                raise
            return {"valid": False, "code": normalized, "discount_rials": 0,
                    "final_price_rials": price, "message": exc.message}
        return {"valid": True, "code": normalized,
                "discount_rials": applied.discount_rials,
                "final_price_rials": applied.price_rials, "message": None}

    def _resolve_discount(self, code, user_id: str, *, plan_id: Optional[str],
                          credit_pack_id: Optional[str], price_rials: int,
                          channel: str) -> _Applied:
        """Validate a code against this purchase and hold a slot for it.

        The caller has already committed nothing: every refusal is raised
        before a Payment exists, so a refused code leaves no order behind.
        """
        if channel != "bazaar":
            raise APIError(400, "DISCOUNT_WRONG_CHANNEL",
                           "کد تخفیف فقط در اپ بازار کار می‌کند.")
        # Lock the code row and re-read it, so two checkouts racing for the
        # last use count against one serialised row. A no-op on SQLite.
        code = self.repo.discount_code_by_code_for_update(code.code) or code
        now = _now()
        if not code.is_active:
            raise APIError(400, "DISCOUNT_CODE_INACTIVE", "این کد غیرفعال شده است.")
        state = discounts.window_state(code.valid_from, code.valid_to, now)
        if state == "not_started":
            raise APIError(400, "DISCOUNT_CODE_NOT_STARTED", "این کد هنوز فعال نشده است.")
        if state == "expired":
            raise APIError(400, "DISCOUNT_CODE_EXPIRED", "این کد منقضی شده است.")
        if code.user_id is not None and code.user_id != user_id:
            raise APIError(400, "DISCOUNT_NOT_FOR_YOU", "این کد برای حساب شما نیست.")
        if not discounts.in_scope(code.scope_plan_ids or [],
                                  code.scope_credit_pack_ids or [],
                                  plan_id=plan_id, credit_pack_id=credit_pack_id):
            raise APIError(400, "DISCOUNT_NOT_APPLICABLE", "این کد برای این پکیج نیست.")
        since = now - timedelta(seconds=settings.DISCOUNT_ORDER_TTL_SECONDS)
        total_paid, user_paid, total_reserved, user_reserved = self.repo.discount_usage(
            code.id, user_id, since)
        if code.max_uses is not None and total_paid + total_reserved >= code.max_uses:
            raise APIError(400, "DISCOUNT_LIMIT_REACHED", "ظرفیت این کد تمام شده است.")
        if (code.max_uses_per_user is not None
                and user_paid + user_reserved >= code.max_uses_per_user):
            raise APIError(400, "DISCOUNT_USER_LIMIT",
                           "شما قبلاً از این کد استفاده کرده‌اید.")
        try:
            discount, final = discounts.compute_price(code.kind, code.value, price_rials)
        except discounts.DiscountRejected as exc:
            raise APIError(400, exc.code, exc.message_fa)
        return _Applied(code_id=code.id, discount_rials=discount, price_rials=final)

    def verify_store_purchase(self, name: str, *, order: str, product_id: str,
                              purchase_token: str, original_json: Optional[str] = None,
                              data_signature: Optional[str] = None,
                              payload: Optional[str] = None,
                              package_name: Optional[str] = None) -> Payment:
        """The app bought through the store; turn its receipt into access.

        Answers only once the purchase is credited — the app treats any 2xx as
        "credited", consumes nothing, and finishes — so every other outcome is
        an error with a code that says whether trying again could help.

        Safe to call more than once for the same subscription, which the app
        does: it re-sends any subscription Bazaar still reports as owned. The
        store's subscription id becomes `gateway_ref`, so one subscription
        credits one Payment, and a repeat only brings the subscription's end
        date up to what the store now reports — which is also how a renewal
        the store has charged lands here. The same holds for a bamboo pack:
        one purchase token credits once. A token this order has never seen,
        arriving after the order was paid, is a second purchase and is
        credited on a Payment of its own (`_repeat_order`).
        """
        # Read without a lock: everything up to and including the store's
        # answer below needs none, and the store call is an HTTP round-trip
        # (up to BAZAAR_TIMEOUT_SECONDS). Holding a row lock — and a pooled
        # connection — across it let a stream of junk receipts against one
        # order (no bearer token is needed) queue up behind that lock.
        payment = self.repo.payment_by_id(order)
        if payment is None or payment.gateway != name:
            raise not_found("PAYMENT_NOT_FOUND", "این سفارش پیدا نشد.")
        is_pack = bool(payment.credit_pack_id)
        if is_pack:
            pack = self.repo.credit_pack_by_id(payment.credit_pack_id)
            sku = (pack.gateway_skus or {}).get(name) if pack else None
            if not sku or product_id != sku or not gateways.is_bamboo_sku(product_id):
                raise bad_request("این رسید برای بستهٔ این سفارش نیست.")
        else:
            plan = self.repo.plan_by_id(payment.plan_id) if payment.plan_id else None
            sku = (plan.gateway_skus or {}).get(name) if plan else None
            # Includes Bazaar's own `trial_subscription`: never a paid plan.
            if (not sku or product_id != sku
                    or not gateways.is_store_plan_sku(name, product_id)):
                raise bad_request("این رسید برای پلن این سفارش نیست.")
        self._check_store_binding(payment, payload, package_name)
        self._check_store_receipt(payment, product_id, purchase_token,
                                  original_json, data_signature)

        try:
            gw = gateways.get_store_gateway(name)
        except Exception as exc:
            log.error("billing: store gateway %r unavailable: %s", name, exc)
            raise APIError(503, "PAYMENT_GATEWAY_UNAVAILABLE",
                           "تأیید خرید موقتاً امکان‌پذیر نیست. لطفاً بعداً دوباره تلاش کنید.")

        verdict = gw.verify_receipt(payment, purchase_token, product_id)
        # Locked from here to the commit, and re-read: another request for
        # this order may have settled it while the store was answering.
        payment = self.repo.payment_by_id_for_update(order)
        if verdict.status == "pending":
            # The store could not answer. The learner may well have paid, so
            # nothing is written off: the row stays pending, and the app's next
            # attempt asks again. A paid order's `raw` is its audit record.
            if payment.status == "pending":
                payment.raw = verdict.raw
            self.db.commit()
            raise APIError(503, "PURCHASE_VERIFICATION_UNAVAILABLE",
                           "تأیید خرید موقتاً امکان‌پذیر نیست. لطفاً بعداً دوباره تلاش کنید.")
        if verdict.status == "failed":
            if payment.status == "pending":
                payment.status = "failed"
                self._release_discount(payment)
                payment.raw = verdict.raw
                payment.verified_at = _now()
            self.db.commit()
            raise APIError(422, "PURCHASE_NOT_ACTIVE",
                           "فروشگاه این خرید را تأیید نکرد." if is_pack else
                           "فروشگاه این خرید را به‌عنوان اشتراک فعال تأیید نکرد.",
                           {"reason": verdict.reason})

        # No amount cross-check, unlike `handle_callback`: Bazaar's
        # subscription response carries no price. The store console sets and
        # charges it, `price_rials` is display-only for a store plan (see the
        # Plan model), and the SKU check above is what ties the receipt to
        # this plan's price tier.
        token_hash = _token_hash(purchase_token)
        # The subscription-wide token when Bazaar sent one, else the purchase
        # token's hash — never the token itself.
        ref = verdict.gateway_ref or f"tok:{token_hash}"
        credited = (self.repo.payment_by_token_hash(name, token_hash)
                    or self.repo.payment_by_ref(name, ref))
        if credited is not None and credited.id != payment.id:
            return self._already_credited(payment, credited, verdict)
        if payment.status == "paid":
            if credited is not None:
                # This order's own purchase again (same token, or the same
                # Bazaar subscription through its linked ref).
                if not is_pack:
                    self._sync_store_subscription(payment, verdict.valid_until)
                    payment.valid_until = verdict.valid_until
                    payment.auto_renewing = verdict.auto_renewing
                self.db.commit()
                return payment
            # A token never seen, on an order already paid: the learner bought
            # again through the same order (an old purchase link). It is a new
            # purchase, and answering 2xx without crediting it would let the
            # app consume what nobody credited. It gets its own Payment.
            payment = self._repeat_order(payment)

        payment.gateway_ref = ref
        payment.purchase_token_hash = token_hash
        payment.product_id = product_id
        payment.initiation_at = verdict.initiation_at
        payment.valid_until = verdict.valid_until
        payment.auto_renewing = verdict.auto_renewing
        payment.raw = verdict.raw
        payment.verified_at = _now()
        try:
            # One commit for both rows, as in `handle_callback`. `settle`
            # flushes, so a conflict can surface there as well as at commit.
            self.settle(payment, ends_at=verdict.valid_until)
            self.db.commit()
        except IntegrityError:
            # Another request credited this purchase between our lookup and
            # our write — `uq_payment_gateway_ref` (or the token hash, or the
            # one-purchase-per-payment ledger rule) refused the second.
            self.db.rollback()
            payment = self.repo.payment_by_id_for_update(order)
            credited = (self.repo.payment_by_token_hash(name, token_hash)
                        or self.repo.payment_by_ref(name, ref))
            if credited is None:
                raise
            if credited.id == payment.id:
                return payment
            return self._already_credited(payment, credited, verdict)
        return payment

    def _repeat_order(self, paid: Payment) -> Payment:
        """A fresh pending Payment buying what `paid` bought, for the same
        learner at the same store: the record of a second purchase made
        through an order that was already paid. Flushed, not committed — the
        caller credits it and commits both together."""
        payment = Payment(user_id=paid.user_id, gateway=paid.gateway,
                          channel=paid.channel, status="pending",
                          plan_id=paid.plan_id, credit_pack_id=paid.credit_pack_id,
                          credits=paid.credits, amount_rials=paid.amount_rials,
                          discount_code_id=paid.discount_code_id,
                          discount_amount_rials=paid.discount_amount_rials)
        self.db.add(payment)
        self.db.flush()
        if paid.discount_code_id:
            # Another purchase through an already-paid discounted order is a
            # second redemption: reserve a slot for it. The caller's `settle`
            # marks it paid and counts the use, like the first.
            self.repo.add_redemption(code_id=paid.discount_code_id, user_id=paid.user_id,
                                     payment_id=payment.id,
                                     amount_rials=paid.discount_amount_rials or 0)
        return payment

    def _already_credited(self, payment: Payment, credited: Payment, verdict) -> Payment:
        """This store subscription already paid for an earlier order.

        The same learner (a second tap on "buy" while subscribed): answer as
        credited, and bring its end date up to date. Someone else: refuse —
        one store account's subscription is one learner's access, and the
        first to redeem it holds it. The new order is left pending, like any
        checkout that was never completed. For a bamboo pack the same rule
        holds and nothing is credited again.
        """
        if credited.user_id != payment.user_id:
            if payment.credit_pack_id:
                raise conflict("PURCHASE_OWNED_BY_ANOTHER_ACCOUNT",
                               "این خرید قبلاً برای حساب دیگری ثبت شده است.")
            raise conflict("SUBSCRIPTION_OWNED_BY_ANOTHER_ACCOUNT",
                           "این اشتراک قبلاً برای حساب دیگری ثبت شده است.")
        if not payment.credit_pack_id:
            self._sync_store_subscription(credited, verdict.valid_until)
        if payment.status != "paid":
            # A paid order's `raw` is its audit record: never overwritten.
            payment.raw = {"already_credited_by": credited.id}
        self.db.commit()
        return credited

    def _sync_store_subscription(self, payment: Payment,
                                 valid_until: Optional[datetime]) -> None:
        """Only ever moves the end date later, and only on the subscription
        this payment created, while it is still the learner's current one.

        Under the learner's lock and re-read, like `settle`: a store re-verify
        racing a web purchase's settle on the same subscription would
        otherwise write back an `ends_at` the other has already moved."""
        if valid_until is None or not payment.subscription_id:
            return
        self.repo.lock_user(payment.user_id)
        sub = self.db.get(Subscription, payment.subscription_id, populate_existing=True)
        if sub is not None and sub.status == "active" and valid_until > sub.ends_at:
            sub.ends_at = valid_until
            plan = self.db.get(Plan, sub.plan_id)
            CreditService(self.db).ensure_plan_periods(
                sub, plan.duration_days if plan is not None else 30)

    def _check_store_binding(self, payment: Payment, payload: Optional[str],
                             package_name: Optional[str]) -> None:
        """Checks that need no signing key, so they always run: the app says
        which package bought it, and the developer payload it bought with is
        this order — or, when the app re-sends a subscription it already owned,
        an earlier order of the same learner."""
        invalid = APIError(422, "RECEIPT_INVALID", "رسید خرید معتبر نیست.")
        expected_package = (settings.MYKET_PACKAGE_NAME if payment.gateway == "myket"
                            else settings.BAZAAR_PACKAGE_NAME)
        if package_name is not None and package_name != expected_package:
            raise invalid
        if not payload:
            raise invalid
        if payload != payment.id:
            started = self.db.get(Payment, payload)
            if (started is None or started.user_id != payment.user_id
                    or started.gateway != payment.gateway):
                raise invalid

    def _check_store_receipt(self, payment: Payment, product_id: str,
                             purchase_token: str, original_json: Optional[str],
                             data_signature: Optional[str]) -> None:
        """With the app's RSA key configured, the receipt must carry Bazaar's
        signature, and what it signed must be this purchase, for this app,
        started by this learner.

        That last part is the one the store API cannot answer: Bazaar confirms
        a token is a live subscription, not whose phone it came from. The
        signed `developerPayload` is the order id the purchase was started
        with, so it has to be one of this learner's own orders — this one, or
        an earlier one when the app re-sends a subscription it already owns.
        Without the key this check is skipped, and a purchase token lifted
        from someone else's phone would be accepted by whoever redeems it
        first.
        """
        if payment.gateway == "myket":
            key = settings.MYKET_RSA_PUBLIC_KEY
            expected_package = settings.MYKET_PACKAGE_NAME
        else:
            key = settings.BAZAAR_RSA_PUBLIC_KEY
            expected_package = settings.BAZAAR_PACKAGE_NAME
        if not key:
            return
        invalid = APIError(422, "RECEIPT_INVALID", "رسید خرید معتبر نیست.")
        if not original_json or not data_signature:
            raise invalid
        if not gateways.verify_purchase_signature(key, original_json, data_signature):
            raise invalid
        try:
            signed = json.loads(original_json)
        except ValueError:
            raise invalid
        if (not isinstance(signed, dict)
                or signed.get("purchaseToken") != purchase_token
                or signed.get("productId") != product_id
                or signed.get("packageName") != expected_package):
            raise invalid
        origin = signed.get("developerPayload")
        if origin != payment.id:
            started = self.db.get(Payment, origin) if origin else None
            if (started is None or started.user_id != payment.user_id
                    or started.gateway != payment.gateway):
                raise invalid

    def handle_callback(self, gateway: str, params: dict) -> Payment:
        ref = (params.get("ref") or params.get("Authority")
               or params.get("authority") or params.get("trackId"))
        if not ref:
            raise bad_request("پاسخ درگاه ناقص بود.")
        # Read without a lock: `gw.verify()` below is a live HTTP round-trip
        # (up to Zarinpal's 20s timeout), and a row lock held across it ties
        # up a pooled connection for every callback queued behind it. The
        # lock is taken after the verdict instead (see below).
        payment = self.repo.payment_by_ref(gateway, ref)
        if payment is None:
            raise not_found("PAYMENT_NOT_FOUND", "این پرداخت پیدا نشد.")
        # Already settled on our side: the PSP retries and learners refresh
        # this page, and neither is a second purchase. Paired with the
        # `uq_payment_gateway_ref` unique constraint, this is what makes a
        # replay safe even though MockGateway.verify() is stateless (it
        # returns "paid" every time for the same ref, so this short-circuit —
        # not the gateway — is what stops a second activation).
        if payment.status == "paid":
            return payment

        # Resolved the same way, and for the same reason, as in checkout():
        # a channel/gateway mismatch or a misconfiguration (e.g. Zarinpal
        # with no merchant id) must not surface as a raw 500 to a learner
        # who is mid-callback. Nothing has been written yet at this point --
        # the row stays exactly as `payment_by_ref_for_update` found it -- so
        # there is nothing to unwind, just a clean error to report.
        try:
            gw = gateways.get_redirect_gateway(gateway)
        except Exception as exc:
            log.error("billing: gateway %r unavailable at callback for payment %s: %s",
                      gateway, payment.id, exc)
            raise APIError(503, "PAYMENT_GATEWAY_UNAVAILABLE",
                           "تأیید پرداخت موقتاً امکان‌پذیر نیست. لطفاً دوباره تلاش کنید.")

        verdict = gw.verify(payment, params)
        # `FOR UPDATE`, and re-read: two callbacks for the same ref -- a PSP
        # retry racing a learner's refresh -- can both have got a verdict
        # (Zarinpal answers the second with 101, "already verified"). The
        # second one blocks here until the first commits, then sees "paid"
        # and returns instead of settling twice. See
        # `payment_by_ref_for_update`'s docstring: a no-op on SQLite, so only
        # real concurrency on PostgreSQL proves it.
        payment = self.repo.payment_by_ref_for_update(gateway, ref)
        if payment.status == "paid":
            return payment
        payment.raw = verdict.raw
        payment.verified_at = _now()

        if verdict.status == "failed":
            payment.status = "failed"
            self.db.commit()
            return payment

        if verdict.status == "pending":
            # Transport failure inside verify() (timeout, network error,
            # malformed response) — see ZarinpalGateway.verify's docstring.
            # The charge may already have gone through on the gateway's side,
            # so this must not read as a decline: leave `payment.status` at
            # "pending" rather than "failed", so a retried callback (the PSP
            # retries, or the learner refreshes) calls verify() again instead
            # of being permanently written off for a charge that may have
            # succeeded. It also must not abort before anything is written:
            # `raw` and `verified_at` are persisted above regardless, so the
            # row carries a record of this attempt even though the outcome
            # is still unknown.
            self.db.commit()
            return payment

        # verdict.status == "paid" from here on.
        #
        # Zarinpal code 101 ("already verified") is the other replay path,
        # distinct from the `payment.status == "paid"` short-circuit above:
        # our own first verify() call succeeded at the bank (money moved),
        # but this process died before persisting `status = "paid"`, so the
        # row is still "pending" when the retried callback lands and calls
        # verify() again. Zarinpal's 101 response is documented to sometimes
        # omit `amount`; the adapter then reads it back as 0, and a naive
        # `verdict.amount_rials != payment.amount_rials` check would reject a
        # payment that genuinely succeeded — denying a paying learner, which
        # is worse than the fraud this check exists to catch. There is no
        # fraud scenario being given up here either: Zarinpal only returns
        # 101 for a transaction it itself already verified as paid, so an
        # already-verified verdict skips the amount cross-check entirely
        # rather than trusting a possibly-zeroed figure. Gated on the
        # Zarinpal gateway specifically: on Zarinpal's PAID branch
        # `verdict.raw` is the server-to-server `data` dict, so `code` is
        # gateway-owned there. This read only happens here, past the
        # `verdict.status == "failed"` return above — on Zarinpal's failed
        # branch `raw` is `dict(params)`, the caller-supplied query string,
        # same as MockGateway's paid branch below. Keep this check below that
        # return if this method is ever restructured; moving it earlier would
        # let caller-supplied params switch off the amount guard. On
        # MockGateway's paid branch `raw` is likewise just `dict(params)`,
        # which is why the gateway-name gate above is required, not optional.
        already_verified = gateway == "zarinpal" and verdict.raw.get("code") == 101
        if not already_verified and verdict.amount_rials != payment.amount_rials:
            log.warning("billing: amount mismatch on %s: %s != %s",
                        payment.id, verdict.amount_rials, payment.amount_rials)
            payment.status = "failed"
            self.db.commit()
            return payment

        # `settle()` no longer commits on its own (see `activate`'s docstring) --
        # its Subscription write and this Payment write land in the SAME
        # transaction, committed together right here. Before this fix,
        # `activate()` committed internally and `handle_callback` committed
        # again afterwards: a crash in between (process kill, DB failover, a
        # deploy) left the Subscription durable while the Payment stayed
        # "pending" forever, so a retried callback would not short-circuit
        # and would call `activate()` a second time -- extending (or, on a
        # first purchase, duplicating) the subscription it had just created.
        # One commit means one atomic outcome: either both rows land, or
        # neither does, and a retry after a real crash starts completely
        # fresh instead of finding a half-applied prior attempt.
        self.settle(payment)
        self.db.commit()
        return payment

    def settle(self, payment: Payment, ends_at: Optional[datetime] = None) -> None:
        """Turn a verified payment into what it bought: bamboo for a pack, a
        subscription for a plan. Does not commit — the caller commits this
        together with the Payment, for the reason given at the call site in
        `handle_callback`.

        Serialised per learner (`lock_user`): what a settle writes depends on
        the learner's current subscription, which another settle may be
        changing at the same moment."""
        self.repo.lock_user(payment.user_id)
        if payment.credit_pack_id:
            CreditService(self.db).grant_purchase(payment)
        else:
            sub = self.activate(payment, ends_at=ends_at)
            payment.subscription_id = sub.id
            # The inviter's first-plan reward; once ever per invitee, so a
            # renewal or a store re-verify settling again pays nothing. Local
            # import, as in ProgressService.award: no cycle through billing.
            from backend.app.services.referral_service import ReferralService
            ReferralService(self.db).on_plan_paid(payment)
        payment.status = "paid"
        self._settle_discount(payment)

    def _settle_discount(self, payment: Payment) -> None:
        """Mark this order's reservation paid and count the use once.

        Idempotent: a re-verify of the same purchase never finds a reserved
        redemption, so the code is counted exactly once per paid payment.
        Does not commit; `settle`'s caller commits it with the Payment."""
        if not payment.discount_code_id:
            return
        redemption = self.repo.redemption_by_payment(payment.id)
        if redemption is None or redemption.status == "paid":
            return
        redemption.status = "paid"
        redemption.settled_at = _now()
        code = self.repo.discount_code_by_id(payment.discount_code_id)
        if code is not None:
            code.paid_uses = (code.paid_uses or 0) + 1

    def _release_discount(self, payment: Payment) -> None:
        """Free a reservation whose purchase the store refused.

        Only a `reserved` redemption is released: a `paid` one belongs to a
        successful purchase and a refused receipt for an already-paid order
        (a second token) must not touch it."""
        if not payment.discount_code_id:
            return
        redemption = self.repo.redemption_by_payment(payment.id)
        if redemption is not None and redemption.status == "reserved":
            redemption.status = "released"
            redemption.settled_at = _now()

    def activate(self, payment: Payment,
                 ends_at: Optional[datetime] = None) -> Subscription:
        """Turn a settled payment into access. Shared by every gateway family.

        `ends_at` is a store's own end date for the subscription it sold. When
        given it wins over `plan.duration_days`: the store renews and charges
        on its own schedule, so ours has to follow it rather than drift. It is
        an absolute date, so a same-plan purchase keeps the later of the two
        instead of adding a period — which is also what makes re-verifying the
        same store subscription harmless.

        Deliberately does not commit -- the caller (`handle_callback`) commits
        this together with `payment.status = "paid"` in one transaction. See
        the comment above that call for why: a caller that committed this on
        its own could leave a durable Subscription behind a Payment that
        never got marked "paid", which is exactly the double-activation
        window this method used to open.
        """
        plan = self.repo.plan_by_id(payment.plan_id)
        if plan is None:
            raise not_found("PLAN_NOT_FOUND", "این پلن پیدا نشد.")
        now = _now()
        current = self.repo.active_subscription(payment.user_id, now, fresh=True)

        if current is not None and current.plan_key_snapshot == plan.key:
            # Same plan while still active: extend from whichever is later, so
            # buying early never costs the learner the days they had left.
            #
            # Re-snapshot all three fields on every renewal: a renewal is a
            # new purchase of TODAY's terms at TODAY's price, not a top-up of
            # the first purchase's terms. `checkout()` already snapshots
            # today's `price_rials` into the new Payment; freezing
            # `limits_snapshot` here while charging that new price would mean
            # a learner who renews right after staff RAISE the plan's caps
            # keeps paying more without ever seeing the caps they are now
            # paying for — indefensible in the direction that matters, even
            # though the same freeze would also stop staff from retroactively
            # SHRINKING what a mid-cycle subscriber already paid for (that
            # protection still holds until the next renewal, same as before).
            current.plan_key_snapshot = plan.key
            current.price_rials_snapshot = plan.price_rials
            current.limits_snapshot = dict(plan.limits or {})
            current.period_credits_snapshot = plan.period_credits
            if ends_at is not None:
                current.ends_at = max(current.ends_at, ends_at)
            else:
                current.ends_at = max(now, current.ends_at) + timedelta(days=plan.duration_days)
            self.db.flush()
            CreditService(self.db).ensure_plan_periods(current, plan.duration_days)
            return current

        if current is not None:
            current.status = "expired"

        sub = Subscription(
            user_id=payment.user_id, plan_id=plan.id, status="active",
            starts_at=now,
            ends_at=ends_at if ends_at is not None else now + timedelta(days=plan.duration_days),
            source="payment", plan_key_snapshot=plan.key,
            price_rials_snapshot=plan.price_rials,
            # `limits_snapshot` has `default=dict` on the model, so leaving
            # this out would silently hard-lock every feature for a paying
            # subscriber. All three snapshot fields are set explicitly here,
            # every time a new row is created. This is NOT the only place a
            # Subscription row is constructed — `SubscriptionView.
            # before_create` in admin/views.py builds one too, for a
            # manually-granted subscription, and fills these same three
            # fields from the selected plan for the same reason.
            limits_snapshot=dict(plan.limits or {}),
            period_credits_snapshot=plan.period_credits)
        self.db.add(sub)
        # `flush()`, not `commit()`: this assigns `sub.id` (a Python-side
        # default, populated on flush) and makes the row visible to the rest
        # of THIS transaction without ending it. The caller commits.
        self.db.flush()
        CreditService(self.db).ensure_plan_periods(sub, plan.duration_days)
        return sub
