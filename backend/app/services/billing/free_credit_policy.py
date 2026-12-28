#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Free credit policy v2 (activation-retention B1).

Decision (docs/plans/activation-retention/README.md):

* a new account gets 10 bamboo once, on its first verified login
  (`welcome:{user_id}`);
* from the Jalali month AFTER first login, each Jalali month adds a full 5
  bamboo (never a top-up to a cap; previous balance is preserved), reference
  `free:{user_id}:{YYYYMM}`;
* accounts that existed before the policy boundary get no new welcome gift
  (even without a welcome history). Their balance is preserved and the
  monthly 5 starts in the Jalali month after the boundary month if eligible;
* months before the policy start and months covered by an active bamboo
  subscription are not eligible; the legacy quota-subscription exception is
  preserved;
* welcome and monthly grants are idempotent by their existing reference, written
  as one lot + one ledger row in one SAVEPOINT, guarded by DB uniqueness;
* versioned (`FREE_CREDIT_POLICY_VERSION`) and disable-able
  (`FREE_CREDIT_POLICY_ENABLED`); disabling stops new grants and never resumes
  the old top-up-to-cap path.

Purchased credit, plan lots, referral gifts, campaign grants and spend order
are untouched.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

import jdatetime
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditLedgerEntry, CreditLot, Plan, PolicyJobCheckpoint, Subscription)
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.repositories.credit_repository import FREE_SOURCES, _now
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService

log = logging.getLogger("billing")


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def policy_start() -> datetime:
    """Boundary instant (naive UTC) from the versioned setting."""
    raw = (settings.FREE_CREDIT_POLICY_STARTED_AT or "").strip()
    if raw:
        try:
            return _naive(datetime.fromisoformat(raw.replace("Z", "+00:00"))) \
                or _naive(datetime.now(timezone.utc))
        except ValueError:
            log.error("billing: invalid FREE_CREDIT_POLICY_STARTED_AT=%r", raw)
    return _naive(datetime.now(timezone.utc))


def policy_active() -> bool:
    return bool(settings.FREE_CREDIT_POLICY_ENABLED)


def policy_note() -> str:
    return f"policy:{settings.FREE_CREDIT_POLICY_VERSION}"


def _free_plan_bamboo(db: Session) -> Optional[Plan]:
    """The live free plan when it is in bamboo mode; None for a legacy quota
    free plan (so the new policy never grants to a pure-quota plan)."""
    free = BillingRepository(db).free_plan()
    if free is None:
        return None
    if free.welcome_credits is None and free.period_credits is None:
        return None
    return free


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.XP_TIMEZONE)


def _tehran_date(moment: datetime) -> date:
    return windows.tehran_today(_naive(moment))


def _next_jalali_month(jy: int, jm: int) -> tuple[int, int]:
    return (jy + 1, 1) if jm == 12 else (jy, jm + 1)


def _jalali_month_bounds_utc(jy: int, jm: int) -> tuple[datetime, datetime]:
    """[start, end) of a Jalali month as naive-UTC instants."""
    start_greg = jdatetime.date(jy, jm, 1).togregorian()
    _, end_greg = windows.jalali_month_bounds(start_greg)
    tz = _tz()
    start_local = datetime.combine(start_greg, time.min, tzinfo=tz)
    end_local = datetime.combine(end_greg + timedelta(days=1), time.min, tzinfo=tz)
    return (_naive(start_local.astimezone(timezone.utc)),
            _naive(end_local.astimezone(timezone.utc)))


def _month_key(jy: int, jm: int) -> str:
    return f"{jy:04d}{jm:02d}"


def monthly_ref(user_id: str, jy: int, jm: int) -> str:
    return f"free:{user_id}:{_month_key(jy, jm)}"


def _month_range(start: tuple[int, int],
                 end: tuple[int, int]) -> list[tuple[int, int]]:
    if start > end:
        return []
    out = []
    jy, jm = start
    while (jy, jm) <= end:
        out.append((jy, jm))
        jy, jm = _next_jalali_month(jy, jm)
    return out


def first_eligible_month(user: User) -> tuple[int, int]:
    """Jalali month after the later of account creation and policy boundary."""
    start_day = _tehran_date(policy_start())
    created = _naive(user.created_at) or _naive(datetime.now(timezone.utc))
    anchor = max(start_day, _tehran_date(created))
    jy, jm = windows.jalali_year_month(anchor)
    return _next_jalali_month(jy, jm)


def _is_bamboo_sub_month(subs: list[Subscription], month_start: datetime,
                         month_end: datetime) -> tuple[bool, bool]:
    """(covered_by_active_bamboo_sub, ambiguous_history) for one month.

    Legacy subscriptions (`period_credits_snapshot is None`) are the existing
    exception and do not exclude the free monthly grant.
    """
    for sub in subs:
        if sub.period_credits_snapshot is None:
            continue
        starts, ends = _naive(sub.starts_at), _naive(sub.ends_at)
        if starts is None or ends is None or ends <= starts:
            return False, True
        # A historical row whose status is now "expired" was still the active
        # bamboo subscription during its [starts_at, ends_at) window — that
        # month must stay excluded so a renewal cannot trigger a duplicate
        # free-monthly grant for an already-covered month.
        if starts < month_end and ends > month_start:
            return True, False
    return False, False


def grant_welcome(db: Session, user: User, *, now: Optional[datetime] = None,
                  commit: bool = False) -> bool:
    """Give the one-time 10 gift to an account created on/after the boundary.

    Never commits unless `commit=True` — verify_otp calls it inside its own
    transaction so the OTP burn, user row, token and gift land atomically.
    """
    if not policy_active():
        return False
    if _free_plan_bamboo(db) is None:
        return False
    amount = int(settings.FREE_CREDIT_WELCOME)
    if amount <= 0:
        return False
    start = policy_start()
    created = _naive(user.created_at) or _naive(now)
    if created is None:
        return False
    if created < start:
        # Pre-boundary account: a missing welcome history is NOT a newcomer.
        return False
    granted = CreditService(db).add_granted_lot(
        user.id, "welcome", amount, f"welcome:{user.id}", note=policy_note())
    if granted:
        log.info("billing: welcome grant user=%s amount=%s policy=%s",
                 user.id, amount, settings.FREE_CREDIT_POLICY_VERSION)
    if granted and commit:
        db.commit()
    return granted


def _subscriptions_for(db: Session, user_id: str) -> list[Subscription]:
    return list(db.execute(
        select(Subscription).where(Subscription.user_id == user_id)
    ).scalars())


def grant_eligible_months(db: Session, user: User, today: Optional[date] = None,
                          *, now: Optional[datetime] = None,
                          subscriptions: Optional[list[Subscription]] = None,
                          commit: bool = False) -> dict[str, Any]:
    """Grant every missing eligible month up to `today`'s Jalali month."""
    result: dict[str, Any] = {"granted": [], "excluded": [], "ambiguous": []}
    if not policy_active():
        return result
    if _free_plan_bamboo(db) is None:
        return result
    amount = int(settings.FREE_CREDIT_MONTHLY)
    if amount <= 0:
        return result
    cap = int(settings.FREE_CREDIT_CAP)
    today = today or windows.tehran_today(now)
    current = windows.jalali_year_month(today)
    start = first_eligible_month(user)
    subs = subscriptions if subscriptions is not None \
        else _subscriptions_for(db, user.id)
    svc = CreditService(db)
    wrote = False
    for jy, jm in _month_range(start, current):
        ref = monthly_ref(user.id, jy, jm)
        if svc.repo.lot_by_ref(ref) is not None:
            continue
        m_start, m_end = _jalali_month_bounds_utc(jy, jm)
        covered, ambiguous = _is_bamboo_sub_month(subs, m_start, m_end)
        if ambiguous:
            result["ambiguous"].append(_month_key(jy, jm))
            continue
        if covered:
            result["excluded"].append(_month_key(jy, jm))
            continue
        # Free bamboo is capped: a month's grant only fills the remaining
        # headroom to FREE_CREDIT_CAP (purchased/plan lots are not counted).
        # A zero-amount lot is still recorded so the month counts as done.
        have = svc.repo.lot_remaining_sum(user.id, FREE_SOURCES, _now())
        grant_amount = max(0, min(amount, cap - have))
        try:
            granted = svc.add_granted_lot(
                user.id, "free_monthly", grant_amount, ref, note=policy_note())
        except IntegrityError:
            # A concurrent worker/user request won the unique ref.
            db.rollback()
            granted = False
        if granted:
            wrote = True
            result["granted"].append(_month_key(jy, jm))
            log.info("billing: free monthly grant user=%s month=%s amount=%s policy=%s",
                     user.id, _month_key(jy, jm), grant_amount,
                     settings.FREE_CREDIT_POLICY_VERSION)
    if wrote and commit:
        db.commit()
    return result


def ensure_free_credit_state(db: Session, user_id: str,
                             today: Optional[date] = None,
                             *, now: Optional[datetime] = None,
                             commit: bool = True) -> dict[str, Any]:
    """Complete any missing welcome gift and eligible monthly grants for one
    learner. Safe to re-run and safe against concurrent callers (refs are
    unique in the database)."""
    out: dict[str, Any] = {"welcome": False, "granted": [], "excluded": [],
                           "ambiguous": []}
    if not policy_active():
        return out
    if _free_plan_bamboo(db) is None:
        return out
    user = db.get(User, user_id)
    if user is None:
        return out
    out["welcome"] = grant_welcome(db, user, now=now, commit=False)
    months = grant_eligible_months(
        db, user, today=today, now=now,
        subscriptions=_subscriptions_for(db, user_id), commit=False)
    out.update(months)
    if (out["welcome"] or out["granted"]) and commit:
        db.commit()
    return out


def apply_monthly_batch(db: Session, as_of: Optional[datetime] = None,
                        batch_size: Optional[int] = None,
                        cursor: Optional[str] = None) -> dict[str, Any]:
    """Periodic catch-up for inactive learners, resumable from `cursor`.

    Walks users ordered by id; grants every missing eligible month (so two
    missed months produce two independent 10-unit ledger rows). Does not touch
    balances directly — only idempotent lots/ledger rows.
    """
    day = windows.tehran_today(as_of or datetime.now(timezone.utc))
    size = batch_size or int(settings.FREE_CREDIT_BATCH_SIZE) or 200
    stmt = select(User).order_by(User.id).limit(size)
    if cursor:
        stmt = select(User).where(User.id > cursor).order_by(User.id).limit(size)
    users = list(db.execute(stmt).scalars())
    summary = {"processed": 0, "welcome_granted": 0, "monthly_grants": 0,
               "excluded_months": 0, "ambiguous_months": 0, "errors": 0,
               "cursor": cursor, "done": len(users) < size}
    if not policy_active() or _free_plan_bamboo(db) is None:
        summary["done"] = True
        return summary
    for user in users:
        try:
            forced = ensure_free_credit_state(db, user.id, today=day, commit=True)
            summary["processed"] += 1
            if forced.get("welcome"):
                summary["welcome_granted"] += 1
            summary["monthly_grants"] += len(forced.get("granted") or [])
            summary["excluded_months"] += len(forced.get("excluded") or [])
            summary["ambiguous_months"] += len(forced.get("ambiguous") or [])
            summary["cursor"] = user.id
        except Exception:  # noqa: BLE001 - one bad row must not stop the batch
            db.rollback()
            summary["errors"] += 1
            log.exception("billing: free-credit batch failed for user %s", user.id)
            summary["cursor"] = user.id
    return summary


def run_resumable_monthly_batch(db: Session, as_of: Optional[datetime] = None,
                                batch_size: Optional[int] = None,
                                checkpoint_key: str = "free_credit_monthly") -> dict[str, Any]:
    """Cron entrypoint: process batches from the saved cursor until done, then
    reset the cursor so the next run re-checks everyone (idempotent by ref).
    Safe to interrupt between batches and re-run."""
    state = db.get(PolicyJobCheckpoint, checkpoint_key)
    if state is None:
        state = PolicyJobCheckpoint(key=checkpoint_key, cursor=None)
        db.add(state)
        db.commit()
    cursor = state.cursor
    total = {"processed": 0, "monthly_grants": 0, "welcome_granted": 0,
             "excluded_months": 0, "ambiguous_months": 0, "errors": 0,
             "batches": 0, "done": False}
    while True:
        summary = apply_monthly_batch(db, as_of=as_of, batch_size=batch_size,
                                      cursor=cursor)
        total["batches"] += 1
        for key in ("processed", "monthly_grants", "welcome_granted",
                    "excluded_months", "ambiguous_months", "errors"):
            total[key] += summary.get(key, 0)
        cursor = summary.get("cursor")
        if summary.get("done"):
            state.cursor = None
            state.updated_at = _naive(datetime.now(timezone.utc))
            db.commit()
            total["done"] = True
            return total
        state.cursor = cursor
        state.updated_at = _naive(datetime.now(timezone.utc))
        db.commit()
        if total["batches"] > 10000:  # defensive runaway guard
            total["done"] = False
            return total


def apply_free_plan_v2(db: Session, *, dry_run: bool = True) -> dict[str, Any]:
    """Align the live free plan row with policy v2 (10/5, open gates, no quota
    ceilings). Dry-run by default; existing balances/lots are never touched."""
    free = BillingRepository(db).free_plan()
    if free is None:
        return {"ok": False, "error": "free plan row not found"}
    before = {"welcome_credits": free.welcome_credits,
              "period_credits": free.period_credits,
              "limits": free.limits}
    target_limits = {key: {} for key in (free.limits or {})}
    # Ensure the four free gates exist even if the row had none. image_read is
    # bamboo-priced (2) and open to the free plan; omitting it hard-locks photo
    # uploads for every unsubscribed learner in bamboo mode.
    for key in ("tutor.message", "tutor.image_read", "roadmap.generate",
                "roadmap.node"):
        target_limits.setdefault(key, {})
    if not dry_run:
        free.welcome_credits = int(settings.FREE_CREDIT_WELCOME)
        free.period_credits = int(settings.FREE_CREDIT_MONTHLY)
        free.limits = target_limits
        db.commit()
    return {"ok": True, "dry_run": dry_run, "before": before,
            "after": {"welcome_credits": int(settings.FREE_CREDIT_WELCOME),
                      "period_credits": int(settings.FREE_CREDIT_MONTHLY),
                      "limits": target_limits}}


def migration_report(db: Session, as_of: Optional[datetime] = None) -> dict[str, Any]:
    """Read-only pre-migration snapshot (B1 item 1). Makes no writes."""
    now = _naive(as_of) or _naive(datetime.now(timezone.utc))
    start = policy_start()
    today = windows.tehran_today(now)
    current = windows.jalali_year_month(today)
    users = list(db.execute(select(User)).scalars())
    old = [u for u in users if (_naive(u.created_at) or now) < start]
    new = [u for u in users if (_naive(u.created_at) or now) >= start]
    welcome_lots = {
        lot.user_id for lot in db.execute(
            select(CreditLot).where(CreditLot.source == "welcome")).scalars()}
    welcome_ledger = {
        e.user_id for e in db.execute(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.kind == "welcome")).scalars()}
    current_ref_like = f"free:%:{_month_key(*current)}"
    current_month_lots = list(db.execute(
        select(CreditLot).where(CreditLot.ref.like(current_ref_like))).scalars())

    subs = list(db.execute(select(Subscription)).scalars())
    active_bamboo = [s for s in subs if s.status == "active"
                     and _naive(s.ends_at) and _naive(s.ends_at) > now
                     and s.period_credits_snapshot is not None]
    active_legacy = [s for s in subs if s.status == "active"
                     and _naive(s.ends_at) and _naive(s.ends_at) > now
                     and s.period_credits_snapshot is None]
    subs_by_user: dict[str, list[Subscription]] = {}
    for sub in subs:
        subs_by_user.setdefault(sub.user_id, []).append(sub)

    free = BillingRepository(db).free_plan()
    welcome_lots_by_user: dict[str, list[CreditLot]] = {}
    for lot in db.execute(select(CreditLot)).scalars():
        welcome_lots_by_user.setdefault(lot.user_id, []).append(lot)

    # Read-only estimate of what the policy would grant from now on.
    estimated_welcome_units = 0
    estimated_monthly_units = 0
    eligible_month_count = 0
    ambiguous_users: list[str] = []
    for sub in subs:
        if sub.period_credits_snapshot is None:
            continue
        starts, ends = _naive(sub.starts_at), _naive(sub.ends_at)
        if starts is None or ends is None or ends <= starts:
            if sub.user_id not in ambiguous_users:
                ambiguous_users.append(sub.user_id)
    for user in users:
        user_lots = welcome_lots_by_user.get(user.id, [])
        refs = {lot.ref for lot in user_lots if lot.ref}
        created = _naive(user.created_at)
        if created is None:
            ambiguous_users.append(user.id)
            continue
        if created >= start and f"welcome:{user.id}" not in refs:
            estimated_welcome_units += int(settings.FREE_CREDIT_WELCOME)
        first = first_eligible_month(user)
        user_subs = subs_by_user.get(user.id, [])
        for jy, jm in _month_range(first, current):
            ref = monthly_ref(user.id, jy, jm)
            if ref in refs:
                continue
            m_start, m_end = _jalali_month_bounds_utc(jy, jm)
            covered, ambiguous = _is_bamboo_sub_month(user_subs, m_start, m_end)
            if ambiguous:
                if user.id not in ambiguous_users:
                    ambiguous_users.append(user.id)
                continue
            if covered:
                continue
            eligible_month_count += 1
            estimated_monthly_units += int(settings.FREE_CREDIT_MONTHLY)

    period = free.period_credits if free else None
    legacy_period = int(period) if period else 0

    return {
        "read_only": True,
        "as_of": now.isoformat(),
        "policy": {
            "enabled": policy_active(),
            "version": settings.FREE_CREDIT_POLICY_VERSION,
            "started_at": start.isoformat(),
            "welcome_credits": int(settings.FREE_CREDIT_WELCOME),
            "monthly_credits": int(settings.FREE_CREDIT_MONTHLY),
        },
        "counts": {
            "total_users": len(users),
            "pre_policy_accounts": len(old),
            "post_policy_accounts": len(new),
            "welcome_lot_accounts": len(welcome_lots),
            "welcome_ledger_accounts": len(welcome_ledger),
            "post_policy_accounts_without_welcome": sum(
                1 for u in new if f"welcome:{u.id}" not in {
                    lot.ref for lot in welcome_lots_by_user.get(u.id, []) if lot.ref}),
            "current_month_charge_rows": len(current_month_lots),
            "deferred_welcome_now": sum(
                1 for u in old if u.id not in welcome_lots and u.id not in welcome_ledger),
            "active_bamboo_subscriptions": len(active_bamboo),
            "active_legacy_subscriptions": len(active_legacy),
            "free_plan_bamboo_mode": bool(
                free is not None and (free.welcome_credits is not None
                                      or free.period_credits is not None)),
        },
        "free_plan": {
            "key": free.key if free else None,
            "welcome_credits": free.welcome_credits if free else None,
            "period_credits": free.period_credits if free else None,
            "limits": free.limits if free else None,
        },
        "estimate": {
            "welcome_units": estimated_welcome_units,
            "monthly_units": estimated_monthly_units,
            "total_new_units": estimated_welcome_units + estimated_monthly_units,
            "eligible_month_grants": eligible_month_count,
            "legacy_current_month_top_up_cap": legacy_period,
            "difference_vs_legacy_units": (
                estimated_welcome_units + estimated_monthly_units - legacy_period),
        },
        "ambiguous": {
            "count": len(ambiguous_users),
            "user_ids": ambiguous_users[:50],
            "note_fa": "کاربرانی که سابقهٔ زمانی/اشتراک آن‌ها مبهم است در گزارش ثبت شدند؛ اعطای آن ماه‌ها انجام نمی‌شود.",
        },
    }


def reverse_policy_grants(db: Session, *, version: Optional[str] = None,
                          dry_run: bool = True) -> dict[str, Any]:
    """Compensating rollback for policy grants that are still unspent.

    Never deletes lots or ledger history and never rewrites a balance wholesale:
    for each still-unspent grant, one compensating ledger row with a negative
    delta is written and only that lot's remaining is zeroed. Spent units are
    left alone (the spend history stays intact). `dry_run=True` only reports.
    """
    note = f"policy:{version or settings.FREE_CREDIT_POLICY_VERSION}"
    entries = list(db.execute(
        select(CreditLedgerEntry).where(
            CreditLedgerEntry.note == note,
            CreditLedgerEntry.kind.in_(("welcome", "free_monthly")),
            CreditLedgerEntry.delta > 0)
    ).scalars())
    count = 0
    units = 0
    for entry in entries:
        if not entry.ref:
            continue
        lot = db.execute(select(CreditLot).where(
            CreditLot.ref == entry.ref)).scalar_one_or_none()
        if lot is None or lot.remaining <= 0:
            continue
        comp_ref = f"rollback:{entry.ref}"[:80]
        if db.execute(select(CreditLedgerEntry).where(
                CreditLedgerEntry.kind == "grant",
                CreditLedgerEntry.ref == comp_ref)).scalar_one_or_none():
            continue
        count += 1
        units += lot.remaining
        if dry_run:
            continue
        amount = lot.remaining
        lot.remaining = 0
        db.add(CreditLedgerEntry(
            user_id=entry.user_id, delta=-amount, kind="grant",
            ref=comp_ref, note=f"rollback:{version or settings.FREE_CREDIT_POLICY_VERSION}"[:200]))
    if not dry_run and count:
        db.commit()
    return {"dry_run": dry_run, "count": count, "units": units, "note": note}
