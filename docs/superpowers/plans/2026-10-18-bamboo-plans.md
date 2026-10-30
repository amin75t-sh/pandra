# Bamboo Plans Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Plans become a bamboo allotment plus feature gates.
- Three tiers, each sold monthly and 6-month.
- Plan bamboo expires at the end of its period. Purchased bamboo never expires.
- The free plan gives 70 bamboo once, then tops back up to 20 each Jalali month.

**Architecture:** Bamboo moves from one balance number to **lots**. A lot is a parcel of bamboo with a source and an optional expiry.
- `CreditService` spends across lots in a fixed order and records which lots each spend touched, so a refund goes back to the same lots.
- `EntitlementService` gets a second mode, "bamboo", chosen per learner by data:
  - a subscription with `period_credits_snapshot` set, or
  - an unsubscribed learner whose free plan has `period_credits` set.
- Every other learner keeps today's quota logic unchanged. So deploying changes nothing until staff set the free plan's numbers (spec step 6, which waits for Zarinpal).

**Tech Stack:** FastAPI + SQLAlchemy 2 (SQLite on prod, Postgres-safe SQL), starlette_admin, pytest. React + MUI + TypeScript frontend (`front/curve`), checked by `node scripts/api-mapping-check.ts` and `tsc -b`.

**Spec:** `docs/superpowers/specs/2026-10-18-bamboo-plans-design.md` (Persian). Read it before any task.

## Global Constraints

**Schema and data**
- No Alembic. New tables come from `create_all`. A new column on an existing table MUST be nullable, because `_sync_missing_columns` only adds nullable columns.
- All stored datetimes are naive UTC, the same as `credit_repository._now()`. Compare `expires_at` against that.
- The Jalali month and Tehran day come from `backend/app/services/billing/windows.py` (`tehran_today`, `jalali_month_bounds`). Never use the server's local date.

**Transactions and integrity**
- Every bamboo write and its ledger row happen in one `db.begin_nested()` SAVEPOINT. Methods documented "does not commit" stay that way.
- Never overspend, even under concurrent requests. A refused spend writes nothing.
- One `ref` is charged once (409 `CREDIT_REF_REUSED` on reuse) and refunded once.
- Ledger invariant, replacing `balance == ledger_sum`: `ledger_sum(user) == SUM(remaining)` over **all** that user's lots, expired included.

**Billing rules**
- Feature keys come only from `features.py` registries. Never use string literals in services.
- Learner-facing copy is Persian with Persian digits (`_fa()` in the backend, `toFa()` in the frontend), and the unit is called «بامبو».
- The 402 for running out of bamboo keeps code `QUOTA_EXCEEDED`, with `details.scope = "credits"` and `resets_at` absent. Shipped clients already handle a missing `resets_at`.
- A legacy subscription (`period_credits_snapshot IS NULL`) behaves exactly as on develop 0735c0c until its `ends_at`, and never spends bamboo.
- Spend order:
  1. lots with an expiry, earliest `expires_at` first;
  2. then `welcome` / `free_monthly`;
  3. then `purchase` / `legacy` / `grant` / `refund`.

  Ties go by `created_at`.

**Running tests**
- Backend: `venv/bin/python -m pytest backend/tests/<file> -q`, run from `web-pwa/`.
- Frontend: `npm run test:api && npx tsc -b`, run from `front/curve`.

## Review Focus

1. **Two concurrent spends race for the last bamboo, split across two lots.** Exactly one succeeds. The balance never goes negative and the ledger invariant holds. (Task 2)
2. **Bazaar re-reports the same subscription with a `valid_until` a few seconds different, and also after a real renewal.** Exactly one `plan` lot per period, with no duplicate and no missing lot. (Task 4)
3. **A refund arrives after its lot expired, or for a spend made before the lot migration (no debit rows).** In the first case nothing becomes spendable. In the second, a non-expiring `refund` lot is created once. (Task 2)
4. **A legacy subscriber while the free plan is already in bamboo mode.** Quota logic and no bamboo spending until `ends_at`. After that, welcome bamboo plus bamboo-mode gates. (Task 5)
5. **The free plan is not activated yet (`period_credits` null).** Today's behaviour, unchanged: free quota first, then purchased bamboo, which is now read from lots. (Task 5)

---

### Task 1: Data model

**Files:**
- Modify: `backend/app/models/billing.py`
- Test: `backend/tests/test_credit_models.py`, `backend/tests/test_db_migrate.py`

**Interfaces:**
- Produces:
  - `Plan.period_credits: Optional[int]`
  - `Plan.welcome_credits: Optional[int]`
  - `Plan.is_featured: Optional[bool]`
  - `Subscription.period_credits_snapshot: Optional[int]`
  - `CreditLot` (`credit_lots`): `id`, `user_id` (FK users, cascade, indexed), `source: str` (String(16)), `amount: int`, `remaining: int`, `expires_at: Optional[datetime]`, `subscription_id: Optional[str]`, `ref: Optional[str]` (String(80), unique), `created_at`. Plus `Index("credit_lots_user_expiry_idx", "user_id", "expires_at")`.
  - `CreditLotDebit` (`credit_lot_debits`): `id`, `ledger_entry_id: str` (indexed), `lot_id: str`, `amount: int`.
  - Module constant `LOT_SOURCES = ("welcome", "free_monthly", "plan", "purchase", "grant", "legacy", "refund")`.

- [ ] **Step 1:** Write the failing tests.
  - `test_credit_lot_ref_is_unique`: two `CreditLot` rows with `ref="welcome:u1"` raise `IntegrityError` on commit.
  - `test_credit_lot_null_refs_do_not_collide`: two rows with `ref=None` commit.
  - `test_sync_adds_bamboo_plan_columns`: in `test_db_migrate.py`'s existing pattern, a `plans`/`subscriptions` table created without the new columns gains `period_credits`, `welcome_credits`, `is_featured` and `period_credits_snapshot` after `_sync_missing_columns`.
- [ ] **Step 2:** Run `venv/bin/python -m pytest backend/tests/test_credit_models.py backend/tests/test_db_migrate.py -q`. Expected: FAIL (`CreditLot` not importable, columns missing).
- [ ] **Step 3:** Add the columns and models above. Update the module docstring's table count. Keep `CreditBalance`; after Task 2 it is legacy and read only by the migration.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(billing): credit lots and bamboo plan columns`.

### Task 2: Lot bookkeeping in CreditService, plus the legacy migration

**Files:**
- Modify: `backend/app/repositories/credit_repository.py`, `backend/app/services/billing/credit_service.py`, `backend/app/database.py`
- Test: `backend/tests/test_credit_service.py` (rewrite `_in_sync` to the new invariant), new `backend/tests/test_credit_lots.py`

**Interfaces:**
- Consumes: Task 1 models.
- Produces (`CreditRepository`; nothing commits):
  - `live_lots(user_id: str, now: datetime) -> list[CreditLot]`: `remaining > 0` and (`expires_at IS NULL` or `> now`), already in spend order.
  - `take(lot_id: str, amount: int) -> bool`: one conditional `UPDATE ... WHERE remaining >= amount`.
  - `give(lot_id: str, amount: int) -> None`.
  - `add_lot(**fields) -> CreditLot` (flushes).
  - `lot_by_ref(ref: str) -> Optional[CreditLot]`.
  - `add_debit(entry_id: str, lot_id: str, amount: int) -> None`.
  - `debits_for(entry_id: str) -> list[CreditLotDebit]`.
  - `lot_remaining_sum(user_id: str, sources: tuple[str, ...], now: datetime) -> int`.
  - `all_lots_remaining(user_id: str) -> int`.
  - `balance(user_id) -> int` becomes the live-lot sum.
- Produces (`CreditService`):
  - `balance` and `spend` keep their signatures and contracts.
  - `refund(user_id, ref) -> bool` keeps its contract, with the rules below.
  - `grant(user_id, delta, note)` keeps its contract:
    - positive: a `grant` lot;
    - negative: taken in spend order, `ValueError("موجودی بامبوی این کاربر کافی نیست.")` when short.
  - `grant_purchase(payment)` adds a `purchase` lot with `ref=f"purchase:{payment.id}"` and its ledger row. It still does not commit.
  - `breakdown(user_id: str) -> dict` returns `{"balance": int, "plan": {"amount": int, "expires_at": str} | None, "free": int, "purchased": int}`. `plan.amount` is the sum of live `plan` lots and `plan.expires_at` is the soonest of their expiries (ISO); `None` when there are no live plan lots.
  - `add_granted_lot(user_id: str, source: str, amount: int, ref: str, expires_at: Optional[datetime] = None, subscription_id: Optional[str] = None) -> bool`:
    - Creates the lot plus a ledger row (`kind=source`, `ref=ref`, `delta=amount`) in one SAVEPOINT.
    - Returns False, writing nothing, when `ref` already exists; the `IntegrityError` race counts as False too.
    - Does not commit.
    - An `amount == 0` grant still records the lot, so that month counts as done.
- Produces (`backend/app/services/billing/credit_service.py`): `migrate_legacy_balances(db: Session) -> int`.
  - For each `credit_balances` row with `balance > 0` and no `legacy:{user_id}` lot, it inserts a `legacy` lot for that amount, with no ledger row: the existing ledger already sums to it.
  - Commits, and returns the number migrated.
  - `database.init_db()` calls it via `_migrate_bamboo_lots()` after `_seed_free_plan()`.

**Spend and refund rules:**
- A spend writes one `spend` ledger row and one `CreditLotDebit` per lot it touched.
- If any `take` fails mid-way, the SAVEPOINT rolls back and `spend` returns False. It may over-deny under a race, but never over-grant.
- A refund gives each debit back to its lot. A lot whose `expires_at <= now` gets its debit back anyway, so the invariant holds, but that amount is not spendable. Log it at info.
- A spend with no debit rows (made before migration) is refunded into a new `refund` lot with `ref=f"refund:{ref}"` and no expiry.

- [ ] **Step 1:** Write the failing tests in `test_credit_lots.py`:
  - `test_spend_takes_expiring_lot_first`: plan lot of 5 expiring tomorrow plus purchase lot of 5. Spend 3, and the plan lot has `remaining == 2` and the purchase lot 5.
  - `test_spend_prefers_free_over_purchased`: welcome 2 plus purchase 5. Spend 3, so welcome is 0 and purchase is 4.
  - `test_expired_lot_is_not_spendable`: a plan lot that expired yesterday has `balance == 0`, and `spend` returns False.
  - `test_spend_across_lots_and_refund_restores_each`: 2 + 2 lots, spend 3 (price 3), refund, and both lots are back to 2.
  - `test_refund_to_expired_lot_is_lost`: spend from a plan lot, move its `expires_at` into the past, refund. `balance == 0` and the invariant holds.
  - `test_refund_of_pre_migration_spend_creates_refund_lot_once`: a bare ledger `spend` row with no debits. Refund twice gives exactly one `refund:` lot.
  - `test_migrate_legacy_balances_is_idempotent`: `CreditBalance(u1, 7)`. Migrate twice gives one `legacy` lot of 7, return values 1 then 0.
  - `test_add_granted_lot_ref_once`: the second call with the same ref returns False and the balance is unchanged.
  - `test_breakdown_splits_sources`: plan 10 (expires D), welcome 3, purchase 4 gives `{"balance": 17, "plan": {"amount": 10, "expires_at": D.isoformat()}, "free": 3, "purchased": 4}`.
  - Keep every existing `test_credit_service.py` test, with `_in_sync` asserting `ledger_sum == all_lots_remaining`.
- [ ] **Step 2:** Run `venv/bin/python -m pytest backend/tests/test_credit_lots.py backend/tests/test_credit_service.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement the repository methods, the CreditService changes and `migrate_legacy_balances` as specified above. Stop writing `credit_balances`.
- [ ] **Step 4:** Run those two files, then the whole billing suite: `venv/bin/python -m pytest backend/tests -q -k "billing or credit or paywall or entitlement"`. Expected: PASS. Tests that asserted `CreditBalance` rows directly get updated to read `CreditService.balance`.
- [ ] **Step 5:** Commit: `feat(billing): spend bamboo across expiring lots`.

### Task 3: Free-plan grants (70 welcome, monthly top-up to 20)

**Files:**
- Modify: `backend/app/services/billing/credit_service.py`
- Test: `backend/tests/test_credit_lots.py`

**Interfaces:**
- Consumes: `add_granted_lot`, `lot_remaining_sum` (Task 2).
- Produces: `CreditService.ensure_free_grants(user_id: str, free_plan: Plan, eligible_for_monthly: bool, today: date) -> None`. It commits only if it wrote something.
  - If `free_plan.welcome_credits` is set: `add_granted_lot(source="welcome", amount=welcome_credits, ref=f"welcome:{user_id}")`.
  - If `free_plan.period_credits` is set and `eligible_for_monthly`: `amount = max(0, period_credits − lot_remaining_sum(user, ("welcome", "free_monthly"), now))`, then `add_granted_lot(source="free_monthly", amount, ref=f"free:{user_id}:{jy:04d}{jm:02d}")`. `(jy, jm)` is the Jalali year and month of `today`; derive it from `windows` and add a helper there if none exists.
  - The welcome grant is made before the monthly top-up in the same call.

- [ ] **Step 1:** Write the failing tests (free plan `welcome_credits=70, period_credits=20`):
  - `test_first_touch_gives_70_and_no_top_up`: balance is 70. A `free:` lot exists with amount 0.
  - `test_top_up_fills_to_20_next_month`: welcome spent down to 5. Calling with a `today` in the next Jalali month adds 15, so the free total is 20.
  - `test_top_up_does_not_stack`: free remaining 20, next month, adds 0.
  - `test_top_up_once_per_month`: calling twice in the same month leaves one lot.
  - `test_no_monthly_when_not_eligible`: `eligible_for_monthly=False` gives a welcome lot only.
  - `test_unset_columns_grant_nothing`: both null, no lots.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `ensure_free_grants`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(billing): free plan welcome and monthly bamboo`.

### Task 4: Plan-period lots

**Files:**
- Modify: `backend/app/services/billing/credit_service.py`, `backend/app/services/billing/billing_service.py` (`activate`, `_sync_store_subscription`), `backend/app/admin/views.py` (`SubscriptionView`)
- Test: `backend/tests/test_credit_lots.py`, `backend/tests/test_billing_api.py`, `backend/tests/test_billing_bazaar.py`, `backend/tests/test_billing_admin.py`

**Interfaces:**
- Consumes: `add_granted_lot`.
- Produces: `CreditService.ensure_plan_periods(sub: Subscription, duration_days: int) -> None`. It does not commit.
  - No-op when `sub.period_credits_snapshot` is None.
  - `n = max(1, round((sub.ends_at − sub.starts_at) / timedelta(days=duration_days)))`.
  - For each `k` in `1..n` with no lot `plan:{sub.id}:{k}`, it adds a `plan` lot of `period_credits_snapshot` expiring at `sub.ends_at`, with `subscription_id=sub.id`. A late-reported store period therefore never arrives already burnt.
- `activate()`:
  - Sets `period_credits_snapshot = plan.period_credits` on a new subscription, and re-snapshots it on a same-plan extend, alongside the three existing snapshots.
  - After `flush()`, calls `ensure_plan_periods(sub, plan.duration_days)`.
- `_sync_store_subscription()`: after moving `ends_at`, calls `ensure_plan_periods`, using the plan's `duration_days`, or 30 if the plan row is gone.
- `SubscriptionView`:
  - `before_create` also fills `period_credits_snapshot`.
  - New `after_create(request, obj)` and `after_edit(request, obj)` call `ensure_plan_periods` and commit.
  - Add `period_credits_snapshot` to `fields` and to both exclude lists.

- [ ] **Step 1:** Write the failing tests:
  - `test_new_subscription_gets_one_plan_lot` (`test_billing_api.py`, mock gateway): a plan with `period_credits=150, duration_days=30` gives one lot of 150 expiring at `sub.ends_at`.
  - `test_six_month_plan_gets_all_bamboo_upfront`: `period_credits=2400, duration_days=180` gives one lot of 2400.
  - `test_early_web_renewal_adds_second_lot_old_keeps_its_expiry`: renewing on day 5 gives lots `:1` (old end) and `:2` (new end).
  - `test_store_repeat_report_with_drift_grants_once` (`test_billing_bazaar.py`): the same subscription reported with `valid_until` +0s and then +40s gives one lot.
  - `test_store_renewal_grants_next_period`: `valid_until` moving one period later gives lot `:2`.
  - `test_plan_switch_keeps_old_lot_until_its_expiry`: buying a different plan expires the old subscription, its lot is still spendable, and a new lot exists.
  - `test_legacy_plan_creates_no_lot`: `period_credits=None` gives no lots.
  - `test_admin_created_subscription_gets_lot` (`test_billing_admin.py`).
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement as specified above.
- [ ] **Step 4:** Run `venv/bin/python -m pytest backend/tests -q -k "billing or credit"`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(billing): plan bamboo per paid period`.

### Task 5: EntitlementService bamboo mode

**Files:**
- Modify: `backend/app/services/billing/features.py`, `backend/app/services/billing/entitlement_service.py`
- Test: new `backend/tests/test_entitlement_bamboo.py`; existing `test_entitlement_service.py`, `test_paywall_*.py` must stay green.

**Interfaces:**
- Consumes: `ensure_free_grants` (Task 3), `breakdown` and `spend` (Task 2).
- Produces:
  - In `features.py`: `FREE_WHEN_UNPRICED = frozenset({DAILY_CHALLENGE})`, with a comment that `FINAL_EXAM_OPEN` joins it when `feat/final-exam-bank` merges.
  - `EntitlementService._resolve` returns a small dataclass `Governance(subscribed: bool, limits: dict, bamboo: bool)`. `limits_for()` keeps returning `dict`, because final-exam's `_entitled` uses it.
  - Before resolving, `check`, `consume` and `snapshot` call `CreditService.ensure_free_grants(user, free_plan, eligible_for_monthly=(no active subscription with period_credits_snapshot set; a legacy subscriber is eligible, per the spec), today=windows.tehran_today())`. They skip it when the free plan has neither column set.

**Bamboo mode, `check(user, key)`:**
1. Key absent from `limits` raises `plan_required` (today's message).
2. A `daily` or `monthly` cap that is full raises today's `quota_exceeded` (the cap is a ceiling).
3. With no price:
   - if `key in FREE_WHEN_UNPRICED`, return;
   - otherwise `log.error` and raise `plan_required(f"«{label}» فعلاً در دسترس نیست.", {"feature": key, "unpriced": True})`.
4. If `balance >= price`, return.
5. Otherwise raise `quota_exceeded(f"بامبوی کافی برای «{label}» نداری؛ {_fa(price)} بامبو لازم است. شارژ کن یا پلن بالاتر بگیر.", {"feature": key, "scope": "credits", "credit_price": price, "credit_balance": balance})`.

**Bamboo mode, `consume`:** the same order.
- Always bump the usage counter first, via `_charge_quota` with the caps, or `{}` when there are none. On a cap overrun, restore it and raise as `check` does.
- Unpriced and free: done. Unpriced and not free: restore the counter, then raise.
- Otherwise `spend(ref or uuid4)`. If that fails, restore the counter and raise the credits 402.

**Bamboo mode, `refund`:** with `ref`, the bamboo goes back AND the counter is decremented. Without one, only the counter.

**Bamboo mode, `snapshot()`:**
- For each feature: `{"locked", "label_fa", "credit_price"}`, plus `daily`/`monthly` only for features with caps.
- `credits` = `CreditService.breakdown()`.
- `plan` adds `"period_credits"`, and for the free plan `"next_top_up_at"`: the next Jalali month start, as ISO.
- The legacy mode output is unchanged, and `credits` there is also `breakdown()`, a superset of `{"balance"}`.

- [ ] **Step 1:** Write the failing tests in `test_entitlement_bamboo.py`. Free plan: `welcome 70 / period 20`. Prices: message 1, image 2. Gates: `tutor.message`, `tutor.image_read`, `roadmap.generate`, `roadmap.node`.
  - `test_free_learner_spends_welcome_bamboo`: consume a message, balance 69.
  - `test_gate_is_absolute_even_with_bamboo`: `adaptive.generate` is absent, and a purchase lot of 100 still gets `PLAN_REQUIRED`.
  - `test_unpriced_open_feature_fails_closed`: remove the image price, `check` raises `PLAN_REQUIRED` with `details["unpriced"] is True`, and no bamboo is spent.
  - `test_unpriced_daily_challenge_is_free`: a plan gating `daily_challenge` passes `check` with balance 0.
  - `test_out_of_bamboo_is_quota_exceeded_scope_credits`: balance 0 gives code `QUOTA_EXCEEDED`, `details["scope"] == "credits"`, and no `resets_at` key.
  - `test_cap_is_a_ceiling_not_an_allowance`: caps `{"daily": 1}` on message. The first consume spends 1 bamboo; the second raises `QUOTA_EXCEEDED` scope `daily`, and the balance drops only once.
  - `test_subscriber_spends_plan_bamboo`: a subscription with `period_credits_snapshot=150` and its lot. Consume, and the plan lot shows 149.
  - `test_legacy_subscriber_unchanged_while_free_plan_is_bamboo`: a subscription with snapshot None and caps `{"daily": 1}`. The second message raises `QUOTA_EXCEEDED` scope `daily`, and the purchase lot is untouched.
  - `test_legacy_free_plan_still_quota_then_bamboo`: free plan columns null, caps exhausted, a purchase lot pays (today's pay-as-you-go).
  - `test_refund_restores_bamboo_and_counter`.
  - `test_snapshot_bamboo_shape`: has `credits.balance/plan/free/purchased`, and `plan.next_top_up_at` for the free plan.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement as specified above. Keep the legacy code paths byte-for-byte where possible: branch on `Governance.bamboo` at the top of each public method.
- [ ] **Step 4:** Run `venv/bin/python -m pytest backend/tests -q`. Expected: all PASS.
- [ ] **Step 5:** Commit: `feat(billing): bamboo-mode entitlement`.

### Task 6: Billing API shape

**Files:**
- Modify: `backend/app/schemas/billing.py`, `backend/app/api/routes/billing.py`
- Test: `backend/tests/test_billing_api.py`

**Interfaces:**
- Produces:
  - `PlanOut` gains `period_credits: Optional[int] = None` and `is_featured: bool = False`.
  - `/plans` orders by `sort_order`.
  - `MeResponse` stays `dict`-typed; its content is Task 5's snapshot.

- [ ] **Step 1:** Write the failing test. `test_plans_expose_period_credits_and_featured`: the `/plans` JSON for a plan with `period_credits=400, is_featured=True` carries both.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Add the fields and map them in `list_plans`.
- [ ] **Step 4:** Run `venv/bin/python -m pytest backend/tests/test_billing_api.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(billing): expose plan bamboo in the API`.

### Task 7: Admin panel

**Files:**
- Modify: `backend/app/admin/views.py` (`PlanView`, `CreditLedgerEntryView` docstring, new `CreditLotView`), plus wherever views are registered (grep `CreditBalanceView(`)
- Test: `backend/tests/test_billing_admin.py`

**Interfaces:**
- `PlanView.fields` gains `period_credits`, `welcome_credits` and `is_featured`.
- `PlanView.validate` adds these rules:
  - `welcome_credits` set on a non-free plan → error `"اعتبار خوش‌آمد فقط برای پلن رایگان است."`;
  - a negative value in either column → error;
  - `period_credits` set and some gated key is in `CREDIT_CHARGEABLE_KEYS − FREE_WHEN_UNPRICED` with no `FeatureCreditPrice` row → error `"«{label}» در این پلن باز است ولی قیمت بامبویی ندارد؛ اول قیمتش را تعیین کنید."`.
- `CreditLotView(ReadOnlyView)`: searchable by `user_id` and `ref`, sorted by `created_at` descending. `CreditBalanceView`'s docstring says it is the pre-lots legacy snapshot.
- The staff grant form keeps its behaviour through `CreditService.grant`, which is lot-based since Task 2.

- [ ] **Step 1:** Write the failing tests:
  - `test_welcome_credits_only_on_free_plan`;
  - `test_bamboo_plan_with_unpriced_open_gate_is_refused`;
  - `test_bamboo_plan_with_priced_gates_saves`;
  - `test_staff_grant_creates_grant_lot`.
- [ ] **Step 2:** Run `venv/bin/python -m pytest backend/tests/test_billing_admin.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement as specified above.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(admin): bamboo plan fields and lot view`.

### Task 8: Seed script for the six plans

**Files:**
- Create: `backend/scripts/seed_bamboo_plans.py`
- Test: `backend/tests/test_seed_bamboo_plans.py`

**Interfaces:** `seed(db: Session, dry_run: bool) -> list[str]` returns the human-readable actions. The CLI is `python -m backend.scripts.seed_bamboo_plans [--apply]`; the default is a dry run.
- It creates any missing `FeatureCreditPrice` rows: `tutor.image_read=2`, `adaptive.generate=3`. Existing prices are never changed.
- Then it creates any missing plans, **archived**, with `gateway_skus={}`:

| key | title_fa | price_rials | duration_days | period_credits | is_featured | sort_order |
|---|---|---|---|---|---|---|
| starter_1m | شروع | 2240000 | 30 | 150 | False | 10 |
| pro_1m | پیگیر | 4490000 | 30 | 400 | True | 20 |
| max_1m | قهرمان | 9080000 | 30 | 900 | False | 30 |
| starter_6m | شروع | 10750000 | 180 | 900 | False | 11 |
| pro_6m | پیگیر | 20200000 | 180 | 2400 | True | 21 |
| max_6m | قهرمان | 38150000 | 180 | 4500 | False | 31 |

- **Gates:** every plan opens `tutor.message`, `tutor.image_read`, `roadmap.generate`, `roadmap.node`, `adaptive.generate` and `daily_challenge`, each as `{}`. `pro_*` and `max_*` also open `final_exam.open` only if that key is in `FEATURE_KEYS`.
- It never touches the free plan or the packs. It prints the spec's step 6 as a reminder instead.

- [ ] **Step 1:** Write the failing tests:
  - `test_dry_run_writes_nothing`;
  - `test_apply_creates_six_archived_plans_with_spec_values` (assert the table above);
  - `test_apply_is_idempotent`;
  - `test_existing_price_is_not_overwritten`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement the script.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(billing): seed script for bamboo plans`.

### Task 9: Frontend types and mappers

**Files:**
- Modify: `front/curve/src/shared/api/billingApi.ts`, `front/curve/src/shared/api/billingMappers.ts`, `front/curve/src/shared/api/client.ts` (detail type: `scope` may be `'credits'`)
- Test: `front/curve/scripts/api-mapping-check.ts`

**Interfaces:**
- **Types:**
  - `Plan` gains `period_credits?: number | null` and `is_featured?: boolean`.
  - `BillingMe.credits` becomes `{ balance: number; plan?: { amount: number; expires_at: string } | null; free?: number; purchased?: number }`.
  - `BillingMe.plan` gains `period_credits?: number | null` and `next_top_up_at?: string | null`.
- **Mappers** (pure):
  - `splitByPeriod(plans: Plan[]): { monthly: Plan[]; sixMonth: Plan[] }`: 180 days goes to `sixMonth`, everything else to `monthly`. Each list keeps the input order.
  - `planTier(p: Plan): string`: strips a trailing `_1m` / `_6m`.
  - `monthlyRials(p: Plan): number`: `Math.round(p.price_rials / (p.duration_days / 30))`.
  - `bambooPerMonth(p: Plan): number | null`.
  - `honestDiscount(six: Plan, monthly: Plan[]): { percent: number; strikeRials: number } | null`:
    - strike = 6 × the same tier's monthly price;
    - `null` when there is no matching tier or `percent <= 0`.
  - `creditsWallLine(wall: { credit_price?: number | null; credit_balance?: number }): string`: «این کار {price} است؛ موجودی شما {balance}.» Reuse `bambooOfferLine`'s wording.
  - `bambooBreakdownLines(c: BillingMe['credits']): string[]`. Example output: «بامبوی پلن: ۱۲۰ (تا ۲۵ آبان ۱۴۰۵)», «رایگان: ۲۰», «خریداری‌شده: ۵۰». Zero lines are omitted, and the date comes from `planExpiryLabel`.
  - `isDowngrade(target: Plan, currentKey: string | null, plans: Plan[]): boolean`: `bambooPerMonth(target)` is less than the current plan's.

- [ ] **Step 1:** Add assertions to `api-mapping-check.ts`, using the seed plans from Task 8:
  - `honestDiscount(starter_6m, monthly)` is `{percent: 20, strikeRials: 13440000}`;
  - pro is 25 / 26940000;
  - max is 30 / 54480000;
  - `monthlyRials(pro_6m) === 3366667`;
  - `bambooPerMonth(max_6m) === 900`;
  - `splitByPeriod` splits 3 / 3;
  - `isDowngrade(starter_1m, 'pro_6m', all) === true`;
  - `bambooBreakdownLines({balance: 20, free: 20})` is `['رایگان: ۲۰ بامبو']`.

  Fix the exact copy in the assertion.
- [ ] **Step 2:** Run `npm run test:api`. Expected: FAIL.
- [ ] **Step 3:** Implement the types and mappers.
- [ ] **Step 4:** Run `npm run test:api && npx tsc -b`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(front): bamboo plan mappers`.

### Task 10: Frontend screens

**Files:**
- Modify: `front/curve/src/shared/components/Paywall.tsx`, `front/curve/src/app/components/UpgradeSheet.tsx`, `front/curve/src/pages/Profile/components/PlanCard.tsx`, `front/curve/src/shared/components/BambooChip.tsx` (if it hides for subscribers)

**Interfaces:** consumes the Task 9 mappers only. Nothing here hard-codes a price, a name or a bamboo number.

**`Paywall`:**
- **Tabs** «ماهانه / ۶ ماهه», shown only when `sixMonth` is non-empty.
- **Plan card** shows:
  - `title_fa`, with the badge «پیشنهاد ما» when `is_featured`;
  - `formatToman(monthlyRials)` + « در ماه»;
  - «{bambooPerMonth} بامبو در ماه» plus «حدود N پیام». `N = bambooPerMonth / current['tutor.message'].credit_price`; hide it when the price is unknown;
  - one feature line per gated key, labelled from `labels`;
  - for 6-month: a struck `formatToman(strikeRials)`, «٪{percent} تخفیف», and «جمع پرداخت {formatToman(price_rials)}».
- **Comparison table:** plans as columns and rows for «بامبو در ماه» plus each feature key. ✓ / – come from gate presence.
- **Downgrade confirm:** a confirm dialog when `isDowngrade`, with the text: «با خرید این پلن، دسترسی‌های پلن فعلی‌ات از همین حالا تمام می‌شود. بامبوی پلن فعلی تا تاریخ خودش می‌ماند.»
- The packs section stays, titled «شارژ».

**`UpgradeSheet`:** when `detail.scope === 'credits'`, it shows `creditsWallLine`, `packsThatHelp` and the plans.

**`PlanCard`:** shows `bambooBreakdownLines`, plus «شارژ رایگان بعدی: {date}» when `next_top_up_at` is set.

**`BambooChip`:** shows the balance for every learner.

- [ ] **Step 1:** Run `npx tsc -b && npm run lint && npm run test:rtl && npm run test:theme`. Expected: PASS before changes; this is the baseline.
- [ ] **Step 2:** Implement the screens as specified above.
- [ ] **Step 3:** Run the same command. Expected: PASS.
- [ ] **Step 4:** Manual smoke via the `run` skill, against a local backend seeded with Task 8 `--apply` and the plans unarchived locally:
  - both tabs render;
  - the discounts read 20/25/30;
  - a 402 with scope credits opens the sheet with packs;
  - the downgrade dialog appears.

  Local only, and `OTP_SENDER=dev_log`.
- [ ] **Step 5:** Commit: `feat(front): three-tier bamboo plans page`.
