#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Purchase → verdict → subscription.

`activate` is the one place a Verdict becomes access, which is why both gateway
families converge here rather than on how a purchase begins.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.errors import APIError, bad_request, not_found
from backend.app.models.billing import Payment, Plan, Subscription
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import gateways

log = logging.getLogger("billing")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class BillingService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = BillingRepository(db)

    def _callback_url(self, gateway: str) -> str:
        base = settings.PAYMENT_CALLBACK_BASE_URL or settings.PUBLIC_BASE_URL
        return f"{base.rstrip('/')}/api/app/billing/callback/{gateway}"

    def checkout(self, user_id: str, plan_id: str, channel: str) -> tuple[Payment, str]:
        plan = self.repo.plan_by_id(plan_id)
        if plan is None:
            raise not_found("PLAN_NOT_FOUND", "این پلن پیدا نشد.")
        if plan.is_archived or plan.is_free:
            raise bad_request("این پلن قابل خریداری نیست.")
        allowed = gateways.available_gateways(channel)
        if not allowed:
            raise bad_request("پرداخت از این نسخه فعلاً در دسترس نیست.")
        name = allowed[0]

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

        payment = Payment(user_id=user_id, plan_id=plan.id,
                          # snapshot: editing the plan later must not rewrite
                          # what this learner was asked to pay
                          amount_rials=plan.price_rials,
                          gateway=name, channel=channel, status="pending")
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

    def handle_callback(self, gateway: str, params: dict) -> Payment:
        ref = (params.get("ref") or params.get("Authority")
               or params.get("authority") or params.get("trackId"))
        if not ref:
            raise bad_request("پاسخ درگاه ناقص بود.")
        # `FOR UPDATE`: `gw.verify()` below is a live HTTP round-trip (up to
        # Zarinpal's 20s timeout), so two callbacks for the same ref -- a
        # PSP retry racing a learner's refresh -- can both reach the
        # `status == "paid"` check below before either has committed a
        # verdict. This lock makes the second one block on the first's
        # transaction and then re-read a settled row instead of racing it.
        # See `payment_by_ref_for_update`'s docstring: this is a no-op on
        # SQLite, so it is not exercised by this test suite -- only real
        # concurrency on PostgreSQL proves it.
        payment = self.repo.payment_by_ref_for_update(gateway, ref)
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

        # `activate()` no longer commits on its own (see its docstring) --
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
        sub = self.activate(payment)
        payment.status = "paid"
        payment.subscription_id = sub.id
        self.db.commit()
        return payment

    def activate(self, payment: Payment) -> Subscription:
        """Turn a settled payment into access. Shared by every gateway family.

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
        current = self.repo.active_subscription(payment.user_id, now)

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
            current.ends_at = max(now, current.ends_at) + timedelta(days=plan.duration_days)
            self.db.flush()
            return current

        if current is not None:
            current.status = "expired"

        sub = Subscription(
            user_id=payment.user_id, plan_id=plan.id, status="active",
            starts_at=now, ends_at=now + timedelta(days=plan.duration_days),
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
            limits_snapshot=dict(plan.limits or {}))
        self.db.add(sub)
        # `flush()`, not `commit()`: this assigns `sub.id` (a Python-side
        # default, populated on flush) and makes the row visible to the rest
        # of THIS transaction without ending it. The caller commits.
        self.db.flush()
        return sub
