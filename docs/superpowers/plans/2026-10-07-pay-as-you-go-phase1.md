# برنامهٔ پیاده‌سازی بامبو (pay-as-you-go) — فاز ۱

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**هدف:** دانش‌آموزِ بدون اشتراک بتواند بستهٔ «بامبو» را از زرین‌پال (وب) بخرد. بعد از تمام شدن سهمیهٔ رایگان، به‌ازای هر استفاده از بامبو کم شود و اگر کار شکست خورد، بامبو به همان منبع برگردد.

**معماری:**
- یک دفتر کلِ فقط‌افزودنی (`credit_ledger`) و یک cache موجودی (`credit_balances`) که همیشه با هم در یک savepoint نوشته می‌شوند.
- `CreditService` مالک موجودی، کسر، بازگشت و اعطاست.
- `EntitlementService` فقط تصمیم می‌گیرد هر شارژ از سهمیه برود یا از بامبو. منبع بازگشت از روی `ref` در دفتر پیدا می‌شود.
- خرید بسته از مسیر فعلی پرداخت (`Payment` + درگاه redirect) می‌گذرد و در `BillingService.settle` به بامبو تبدیل می‌شود.

**تکنولوژی:** FastAPI، SQLAlchemy 2.0.44، Pydantic 2.12، starlette-admin 1.0.1، pytest روی SQLite. فرانت: React + MUI + TypeScript (Vite)، چک‌ها با `node scripts/api-mapping-check.ts`.

**Spec:** `docs/superpowers/specs/2026-10-07-pay-as-you-go-design.md` (پیش‌زمینه: `docs/superpowers/specs/2026-09-22-paywall-design.md`)

**دایرکتوری کار:** `web-pwa/`، برنچ `feat/pay-as-you-go`. همهٔ مسیرها نسبت به `web-pwa/` هستند.

**دستورها:**
- تست بک‌اند: `venv/bin/python -m pytest <path> -q -p no:cacheprovider`
- تست فرانت (در `front/curve`): `npm run -s test:api`، `npx tsc -b`، `npm run -s lint`
- **فایل‌های `.md` در `.gitignore` هستند:** هر سند را با `git add -f` اضافه کنید.

## Global Constraints

- نام در UI همه‌جا **«بامبو»** است. در کد، نام `credits` است.
- بامبو **هیچ‌وقت برای کاربرِ دارای اشتراک فعال** مصرف نمی‌شود و به او پیشنهاد هم نمی‌شود.
- بدون اشتراک: **اول سهمیهٔ پلن رایگان، بعد بامبو.** ویژگیِ قفل در پلن رایگان فقط وقتی با بامبو باز می‌شود که در `feature_credit_prices` قیمت داشته باشد.
- بامبو منقضی نمی‌شود.
- کدهای ۴۰۲ تغییر نمی‌کنند (`PLAN_REQUIRED` / `QUOTA_EXCEEDED`). فقط `credit_price` و `credit_balance` به `details` اضافه می‌شوند، و فقط برای کاربر بدون اشتراک.
- **پیام‌های ۴۰۲ (کلمه‌به‌کلمه):**
  - با قیمت، سهمیه تمام: `سهمیهٔ «{label}» برای {امروز|این ماه} تمام شد. با {price} بامبو ادامه بده یا اشتراک بگیر.`
  - با قیمت، قفل: `«{label}» در پلن رایگان نیست. با {price} بامبو استفاده کن یا اشتراک بگیر.`
  - عددها با ارقام فارسی نوشته می‌شوند.
- SKU بسته در فروشگاه‌ها با `bamboo_` شروع می‌شود؛ پنل این را چک می‌کند.
- **فاز ۱ فقط وب:**
  - روی کانال فروشگاه (`bazaar` / `myket`)، `GET /plans` فهرست `credit_packs` خالی برمی‌گرداند.
  - روی کانال فروشگاه، checkout بسته ۴۰۰ می‌دهد.
- خطای validation بدنهٔ درخواست در این اپ **۴۰۰ `BAD_REQUEST`** است، نه ۴۲۲ (`main.py:152`).
- هیچ push، merge یا deploy‌ای انجام نمی‌شود.
- **مبنای تست:** روی `develop` از قبل ۳۲ تست شکست می‌خورند (پیوست الف). معیار هر task این است که **شکست جدیدی** نسبت به این فهرست اضافه نشود.

## Review Focus

1. **کار در حال اجرا وقتی بامبو کم می‌شود دست‌نخورده می‌ماند.** برای ویژگیِ قفل، `consume` قبل از کسر بامبو هیچ commitی نکرده است. اگر نوشتن در دفتر خطا بدهد، نباید نوشته‌های commitنشدهٔ route (مثلاً job ساخته‌شده) را rollback کند. از `begin_nested` استفاده می‌شود؛ تست در Task 2.
2. **refund ِ همان `ref` دو بار اجرا می‌شود** (worker دوباره تلاش می‌کند، یا خطای استریم دو بار fire می‌شود). کاربر باید دقیقاً یک بار بامبو پس بگیرد. تست در Task 2 و Task 4.
3. **callback زرین‌پال تکرار می‌شود، یا بسته بعد از checkout ویرایش یا بایگانی می‌شود.** بامبو یک بار و به مقدار لحظهٔ checkout داده می‌شود. تست در Task 5.
4. **کاربری که اشتراکش وسط کار تمام می‌شود.** بازگشت از روی دفتر به منبع درست می‌رود، نه بر اساس وضعیت فعلی کاربر. تست در Task 3.
5. **کاربر با اشتراک فعال در `/me` و ۴۰۲ هیچ قیمت بامبویی نمی‌بیند**، چون برای او بامبو راه‌حل نیست. تست در Task 3.

---

## نقشهٔ فایل‌ها

| فایل | مسئولیت | Task |
|---|---|---|
| `backend/app/models/billing.py` | مدل‌های `CreditPack`، `CreditBalance`، `CreditLedgerEntry`، `FeatureCreditPrice`؛ ستون‌های جدید `Payment` | 1 |
| `backend/app/database.py` | مهاجرت `_relax_payment_plan_id` | 1 |
| `backend/app/repositories/billing_repository.py` | تابع `dialect_insert`؛ کوئری‌های بسته | 2, 5 |
| `backend/app/repositories/credit_repository.py` (جدید) | دسترسی دادهٔ بامبو | 2 |
| `backend/app/services/billing/credit_service.py` (جدید) | منطق بامبو (کسر، بازگشت، اعطا، خرید) | 2 |
| `backend/app/services/billing/entitlement_service.py` | انتخاب منبع (سهمیه یا بامبو)، ۴۰۲ با پیشنهاد بامبو، snapshot | 3 |
| `backend/app/api/routes/tutor.py`، `adaptive_learning.py`، `backend/app/workers/adaptive_jobs.py` | `ref` در سه محل بازگشت | 4 |
| `backend/app/schemas/billing.py`، `backend/app/api/routes/billing.py`، `backend/app/services/billing/billing_service.py` | checkout بسته، `settle` | 5 |
| `backend/app/admin/views.py` | چهار view بامبو | 6 |
| `front/curve/src/shared/api/{billingApi,client,billingMappers}.ts`، `scripts/api-mapping-check.ts` | قرارداد API و mapperها | 7 |
| `front/curve/src/assets/bamboo.svg`، `Paywall.tsx`، `usePlanPurchase.ts`، `PlansPage.tsx`، `UpgradeSheet.tsx`، `CallbackPage.tsx` | UI | 8 |

---

### Task 1: مدل داده و مهاجرت `payments.plan_id`

**Files:**
- Modify: `backend/app/models/billing.py`
- Modify: `backend/app/database.py` (یک تابع جدید بعد از `_drop_legacy_tutor_session_unique`، و یک خط در `init_db`)
- Test: `backend/tests/test_credit_models.py` (جدید)

**Interfaces:**
- Produces:
  - `CreditPack`، `CreditBalance`، `CreditLedgerEntry`، `FeatureCreditPrice` در `backend.app.models.billing`
  - `Payment.plan_id: Optional[str]`، `Payment.credit_pack_id: Optional[str]`، `Payment.credits: Optional[int]`
  - `backend.app.database._relax_payment_plan_id(bind) -> None`

- [ ] **Step 1: تست شکست‌خورنده را بنویسید**

`backend/tests/test_credit_models.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo schema, and the one-off migration that lets a Payment buy a pack."""
import re

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from backend.app.database import Base, _relax_payment_plan_id
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditBalance, CreditLedgerEntry, CreditPack, FeatureCreditPrice, Payment)


def _engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False},
                         poolclass=StaticPool)


@pytest.fixture
def db():
    eng = _engine()
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, autoflush=False, autocommit=False)()
    s.add(User(id="u1", phone="+989120000001"))
    s.commit()
    yield s
    s.close()


def test_a_spend_ref_cannot_be_charged_twice(db):
    db.add(CreditLedgerEntry(user_id="u1", delta=-1, kind="spend", ref="r1"))
    db.commit()
    db.add(CreditLedgerEntry(user_id="u1", delta=-1, kind="spend", ref="r1"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_a_spend_and_its_refund_share_a_ref(db):
    db.add(CreditLedgerEntry(user_id="u1", delta=-1, kind="spend", ref="r1"))
    db.add(CreditLedgerEntry(user_id="u1", delta=1, kind="refund", ref="r1"))
    db.commit()


def test_a_payment_credits_bamboo_at_most_once(db):
    db.add(CreditLedgerEntry(user_id="u1", delta=50, kind="purchase", payment_id="p1"))
    db.commit()
    db.add(CreditLedgerEntry(user_id="u1", delta=50, kind="purchase", payment_id="p1"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_rows_without_a_ref_do_not_collide(db):
    """NULL never equals NULL in a UNIQUE index, on SQLite and PostgreSQL."""
    db.add(CreditLedgerEntry(user_id="u1", delta=5, kind="grant", note="a"))
    db.add(CreditLedgerEntry(user_id="u1", delta=5, kind="grant", note="b"))
    db.commit()


def test_a_payment_can_buy_a_pack_instead_of_a_plan(db):
    db.add(CreditPack(id="k1", key="bamboo-50", title_fa="۵۰ بامبو",
                      credits=50, price_rials=200_000))
    db.add(Payment(user_id="u1", plan_id=None, credit_pack_id="k1", credits=50,
                   amount_rials=200_000, gateway="mock", channel="web"))
    db.commit()
    assert db.query(Payment).one().plan_id is None


def test_balance_and_price_rows(db):
    db.add(CreditBalance(user_id="u1", balance=7))
    db.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    db.commit()
    assert db.get(CreditBalance, "u1").balance == 7
    assert db.get(FeatureCreditPrice, "tutor.message").credits == 1


# ---- migration --------------------------------------------------------------
def _old_shape_engine():
    """`payments` exactly as a database created before this change has it:
    `plan_id NOT NULL`, its two indexes, both unique constraints, one row."""
    eng = _engine()
    Base.metadata.create_all(eng, tables=[User.__table__])
    # The migration leaves `PRAGMA foreign_keys=ON` on this single shared
    # connection, so the user must exist: otherwise every later insert would
    # fail on the foreign key and the unique-constraint checks below would
    # pass for the wrong reason.
    seed = sessionmaker(bind=eng)()
    seed.add(User(id="u1", phone="+989120000001"))
    seed.commit()
    seed.close()
    ddl = str(CreateTable(Payment.__table__).compile(eng))
    ddl, n = re.subn(r"(plan_id VARCHAR\(36\))", r"\1 NOT NULL", ddl, count=1)
    assert n == 1
    with eng.begin() as conn:
        conn.exec_driver_sql(ddl)
        for idx in Payment.__table__.indexes:
            idx.create(conn)
        conn.execute(text(
            "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
            "gateway_ref, channel, status, purchase_token_hash) VALUES "
            "('p1', 'u1', 'plan1', 100, 'mock', 'ref1', 'web', 'paid', 'h1')"))
    return eng


def _plan_id_nullable(eng) -> bool:
    col = next(c for c in inspect(eng).get_columns("payments") if c["name"] == "plan_id")
    return bool(col["nullable"])


def test_migration_relaxes_plan_id_and_keeps_rows_indexes_and_constraints():
    eng = _old_shape_engine()
    assert not _plan_id_nullable(eng)

    _relax_payment_plan_id(eng)
    _relax_payment_plan_id(eng)  # idempotent: the second run is a no-op

    assert _plan_id_nullable(eng)
    with eng.begin() as conn:
        assert conn.execute(text(
            "SELECT plan_id FROM payments WHERE id = 'p1'")).scalar() == "plan1"
        conn.execute(text(
            "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
            "channel, status) VALUES ('p2', 'u1', NULL, 1, 'mock', 'web', 'pending')"))
    names = {i["name"] for i in inspect(eng).get_indexes("payments")}
    assert {"ix_payments_user_id", "ix_payments_plan_id"} <= names
    with pytest.raises(IntegrityError):  # uq_payment_gateway_ref survived
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
                "gateway_ref, channel, status) VALUES "
                "('p3', 'u1', 'x', 1, 'mock', 'ref1', 'web', 'paid')"))
    with pytest.raises(IntegrityError):  # UNIQUE (purchase_token_hash) survived
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
                "channel, status, purchase_token_hash) VALUES "
                "('p4', 'u1', 'x', 1, 'mock', 'web', 'paid', 'h1')"))


def test_migration_is_a_noop_on_a_fresh_database():
    eng = _engine()
    Base.metadata.create_all(eng)
    _relax_payment_plan_id(eng)
    assert _plan_id_nullable(eng)


def test_migration_is_a_noop_without_a_payments_table():
    _relax_payment_plan_id(_engine())
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_credit_models.py -q -p no:cacheprovider`
Expected: FAIL با `ImportError: cannot import name 'CreditBalance'` (یا `_relax_payment_plan_id`).

- [ ] **Step 3: مدل‌ها را اضافه کنید**

در `backend/app/models/billing.py`، داخل کلاس `Payment`، خط `plan_id` را با این عوض کنید:

```python
    # Nullable since bamboo: a Payment buys exactly one of a plan or a credit
    # pack (`credit_pack_id`), never both, never neither — BillingService is
    # what holds that. A database that predates this is relaxed once by
    # `database._relax_payment_plan_id`; `_sync_missing_columns` cannot.
    plan_id: Mapped[Optional[str]] = mapped_column(String(36), index=True, nullable=True)
```

و در انتهای ستون‌های `Payment` (بعد از `auto_renewing`، قبل از `__table_args__`) اضافه کنید:

```python
    # Bamboo purchases only. `credits` is the pack's size at checkout: editing
    # the pack in the panel later must not change what this order delivers,
    # and `raw` cannot carry it because `handle_callback` overwrites `raw`
    # with the gateway's verdict before settling.
    credit_pack_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    credits: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
```

در انتهای فایل اضافه کنید:

```python
class CreditPack(Base):
    """A bundle of bamboo (the learner-facing name for credits) staff sell.

    Like `Plan`, this is product configuration authored in the panel. For a
    store, `gateway_skus` names the store's product and the store console owns
    the price; `price_rials` is then display-only. Never deleted, only
    archived — a Payment keeps pointing at the pack it bought.
    """
    __tablename__ = "credit_packs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    title_fa: Mapped[str] = mapped_column(String(80))
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    price_rials: Mapped[int] = mapped_column(Integer, nullable=False)
    gateway_skus: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class CreditBalance(Base):
    """One learner's bamboo, as a cache of SUM(credit_ledger.delta).

    It exists so a debit can be one conditional UPDATE (`WHERE balance >=
    cost`), which is atomic on SQLite and PostgreSQL alike. Every change to it
    is written in the same transaction as the ledger row that explains it
    (see CreditService), so the two never disagree.
    """
    __tablename__ = "credit_balances"
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class CreditLedgerEntry(Base):
    """Append-only bamboo history: purchase, spend, refund, grant.

    The two unique constraints are the idempotency guards. `(kind, ref)`: one
    unit of work is charged once and refunded once (a spend and its refund
    share the ref). `payment_id`: one payment credits once. Both are NULL on
    the kinds that do not use them, and NULLs never collide.
    """
    __tablename__ = "credit_ledger"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    feature_key: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    ref: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("kind", "ref", name="uq_credit_ledger_kind_ref"),
        UniqueConstraint("payment_id", name="uq_credit_ledger_payment"),
    )


class FeatureCreditPrice(Base):
    """What one use of a feature costs in bamboo. No row: not for sale with
    bamboo. Keys are the closed registry in services/billing/features.py,
    checked by the panel at save time."""
    __tablename__ = "feature_credit_prices"
    feature_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
```

docstring ابتدای فایل (`"""SQLAlchemy models for the paywall: ...`) را هم به‌روز کنید: «Four new tables» را به «The paywall's four tables, and bamboo's four» تغییر دهید.

- [ ] **Step 4: مهاجرت را اضافه کنید**

در `backend/app/database.py`، `import re` را به importها اضافه کنید. این تابع را بعد از `_drop_legacy_tutor_session_unique` بگذارید:

```python
def _relax_payment_plan_id(bind) -> None:
    """Drop NOT NULL from `payments.plan_id`, once.

    A bamboo purchase is a Payment with `credit_pack_id` and no plan. A table
    created before that carries `plan_id NOT NULL`, which `_sync_missing_columns`
    (additive only) cannot change. PostgreSQL: one ALTER. SQLite cannot alter a
    column, so the table is rebuilt from its own stored DDL with only that
    constraint removed — every other column, both unique constraints and the
    indexes come back exactly as they were. Idempotent: returns when the column
    is already nullable (a fresh database, or a second boot).
    """
    insp = sa_inspect(bind)
    if "payments" not in set(insp.get_table_names()):
        return
    col = next((c for c in insp.get_columns("payments") if c["name"] == "plan_id"), None)
    if col is None or col["nullable"]:
        return

    if bind.dialect.name != "sqlite":
        with bind.begin() as conn:
            conn.execute(sa_text("ALTER TABLE payments ALTER COLUMN plan_id DROP NOT NULL"))
        log.warning("init_db: dropped NOT NULL from payments.plan_id")
        return

    with bind.connect() as conn:
        ddl = conn.execute(sa_text(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='payments'")).scalar()
        index_ddl = [row[0] for row in conn.execute(sa_text(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND tbl_name='payments' AND sql IS NOT NULL"))]
    new_ddl, relaxed = re.subn(r"(\bplan_id\s+VARCHAR\(36\))\s+NOT NULL", r"\1", ddl, count=1)
    new_ddl, renamed = re.subn(r'^CREATE TABLE\s+"?payments"?', 'CREATE TABLE "payments_new"',
                               new_ddl, count=1)
    if relaxed != 1 or renamed != 1:
        raise RuntimeError("init_db: payments DDL has an unexpected shape; "
                           "relax payments.plan_id by hand")
    cols = ", ".join(f'"{c["name"]}"' for c in insp.get_columns("payments"))
    # Same transaction dance as `_drop_legacy_tutor_session_unique`.
    with bind.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("BEGIN")
        try:
            conn.exec_driver_sql(new_ddl)
            conn.exec_driver_sql(
                f'INSERT INTO "payments_new" ({cols}) SELECT {cols} FROM "payments"')
            conn.exec_driver_sql('DROP TABLE "payments"')
            conn.exec_driver_sql('ALTER TABLE "payments_new" RENAME TO "payments"')
            for sql in index_ddl:
                conn.exec_driver_sql(sql)
            conn.exec_driver_sql("PRAGMA foreign_key_check")
            conn.exec_driver_sql("COMMIT")
        except Exception:
            conn.exec_driver_sql("ROLLBACK")
            raise
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    log.warning("init_db: rebuilt payments to drop NOT NULL from plan_id")
```

در `init_db()`، بلافاصله بعد از `_sync_missing_columns(engine)` اضافه کنید:

```python
    _relax_payment_plan_id(engine)
```

(بعد از sync، تا ستون‌های `credit_pack_id` و `credits` در فهرست ستون‌های کپی باشند.)

- [ ] **Step 5: اجرا کنید و ببینید که پاس می‌شود**

Run: `venv/bin/python -m pytest backend/tests/test_credit_models.py backend/tests/test_billing_models.py -q -p no:cacheprovider`
Expected: همه PASS.

- [ ] **Step 6: روی دیتابیس dev واقعی امتحان کنید**

Run: `cp output/roadmaps.db /private/tmp/roadmaps-copy.db && DATABASE_URL=sqlite:////private/tmp/roadmaps-copy.db PYTHONPATH=. venv/bin/python -c "from backend.app.database import init_db; init_db(); init_db(); print('ok')"`
Expected: `ok`. در اجرای اول warning «rebuilt payments» و در اجرای دوم هیچ warningی برای payments.

- [ ] **Step 7: Commit**

```bash
git add backend/app/models/billing.py backend/app/database.py backend/tests/test_credit_models.py
git commit -m "feat(billing): bamboo tables and nullable payments.plan_id"
```

---

### Task 2: `CreditRepository` و `CreditService`

**Files:**
- Modify: `backend/app/repositories/billing_repository.py` (استخراج `dialect_insert`)
- Create: `backend/app/repositories/credit_repository.py`
- Create: `backend/app/services/billing/credit_service.py`
- Test: `backend/tests/test_credit_service.py` (جدید)

**Interfaces:**
- Consumes (از Task 1): مدل‌های `CreditBalance`، `CreditLedgerEntry`، `FeatureCreditPrice`، `Payment.credits`
- Produces:
  - `dialect_insert(db: Session)` در `billing_repository`
  - `CreditService(db)` با این متدها:
    - `.balance(user_id: str) -> int`
    - `.price(feature_key: str) -> Optional[int]`
    - `.spend(user_id: str, feature_key: str, ref: str, units: int = 1) -> bool`. commit می‌کند؛ اگر قیمت یا موجودی کافی نباشد `False` و بدون نوشتن. اگر `ref` تکراری باشد `APIError 409 CREDIT_REF_REUSED`.
    - `.refund(user_id: str, ref: str) -> bool`. commit می‌کند؛ اگر این `ref` با بامبو شارژ شده بود `True` (حتی اگر قبلاً برگشته باشد)، وگرنه `False` و بدون نوشتن.
    - `.grant(user_id: str, delta: int, note: str) -> CreditLedgerEntry`. commit می‌کند؛ `ValueError` برای ۰ یا کسر بیش از موجودی.
    - `.grant_purchase(payment: Payment) -> None`. **commit نمی‌کند**.
    - `.ledger_sum(user_id: str) -> int`

- [ ] **Step 1: تست شکست‌خورنده را بنویسید**

`backend/tests/test_credit_service.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo bookkeeping: atomic debit, idempotent refund, ledger == balance."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
from backend.app.errors import APIError
from backend.app.models.adaptive_learning import GenerationJob
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditBalance, CreditLedgerEntry, FeatureCreditPrice, Payment)
from backend.app.services.billing.credit_service import CreditService

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(User(id="u2", phone="+989120000002"))
    s.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    s.add(FeatureCreditPrice(feature_key="adaptive.generate", credits=3))
    s.commit()
    yield s
    s.close()


def _in_sync(db, user_id="u1"):
    svc = CreditService(db)
    assert svc.balance(user_id) == svc.ledger_sum(user_id)


def test_no_row_means_zero_balance_and_no_price(db):
    svc = CreditService(db)
    assert svc.balance("u1") == 0
    assert svc.price("daily_challenge") is None


def test_grant_then_spend(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "welcome")
    assert svc.spend("u1", "adaptive.generate", "r1") is True
    assert svc.balance("u1") == 2
    _in_sync(db)


def test_spending_more_than_the_balance_writes_nothing(db):
    svc = CreditService(db)
    svc.grant("u1", 2, "x")
    assert svc.spend("u1", "adaptive.generate", "r1") is False
    assert svc.balance("u1") == 2
    assert db.query(CreditLedgerEntry).filter_by(kind="spend").count() == 0
    _in_sync(db)


def test_spending_with_no_balance_row_is_refused(db):
    assert CreditService(db).spend("u1", "tutor.message", "r1") is False


def test_a_feature_without_a_price_cannot_be_bought(db):
    svc = CreditService(db)
    svc.grant("u1", 10, "x")
    assert svc.spend("u1", "daily_challenge", "r1") is False
    assert svc.balance("u1") == 10


def test_units_multiply_the_price(db):
    svc = CreditService(db)
    svc.grant("u1", 10, "x")
    assert svc.spend("u1", "adaptive.generate", "r1", units=2) is True
    assert svc.balance("u1") == 4


def test_the_last_unit_goes_to_exactly_one_spender(db):
    svc = CreditService(db)
    svc.grant("u1", 3, "x")
    assert svc.spend("u1", "adaptive.generate", "a") is True
    assert svc.spend("u1", "adaptive.generate", "b") is False
    assert svc.balance("u1") == 0


def test_a_reused_ref_is_a_conflict_and_charges_nothing(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "tutor.message", "r1")
    with pytest.raises(APIError) as err:
        svc.spend("u1", "tutor.message", "r1")
    assert err.value.status_code == 409
    assert svc.balance("u1") == 4
    _in_sync(db)


def test_a_failed_spend_keeps_the_callers_uncommitted_work(db):
    """Review Focus #1: for a feature the free plan locks, nothing commits
    before the bamboo charge, so a ledger failure must not roll back the
    route's own pending writes."""
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "tutor.message", "r1")
    db.add(GenerationJob(id="job-pending", kind="roadmap", owner_id="u1",
                         session_id="s1", idempotency_key="k", payload={}))
    with pytest.raises(APIError):
        svc.spend("u1", "tutor.message", "r1")
    db.commit()
    assert db.get(GenerationJob, "job-pending") is not None


def test_refund_returns_exactly_what_was_spent_once(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "adaptive.generate", "r1")
    assert svc.refund("u1", "r1") is True
    assert svc.refund("u1", "r1") is True  # second refund: answered, not paid
    assert svc.balance("u1") == 5
    assert db.query(CreditLedgerEntry).filter_by(kind="refund").count() == 1
    _in_sync(db)


def test_refund_of_a_ref_bamboo_never_paid_for_is_declined(db):
    assert CreditService(db).refund("u1", "never-charged") is False


def test_refund_never_credits_another_learners_spend(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "tutor.message", "r1")
    assert svc.refund("u2", "r1") is False
    assert svc.balance("u2") == 0


def test_a_negative_grant_cannot_overdraw(db):
    svc = CreditService(db)
    svc.grant("u1", 2, "x")
    with pytest.raises(ValueError):
        svc.grant("u1", -3, "too much")
    assert svc.balance("u1") == 2
    svc.grant("u1", -2, "correction")
    assert svc.balance("u1") == 0
    _in_sync(db)


def test_a_zero_grant_is_rejected(db):
    with pytest.raises(ValueError):
        CreditService(db).grant("u1", 0, "nothing")


def test_grant_purchase_credits_the_payments_snapshot_without_committing(db):
    payment = Payment(id="pay1", user_id="u1", credit_pack_id="k1", credits=50,
                      amount_rials=1, gateway="mock", channel="web")
    db.add(payment)
    db.flush()
    CreditService(db).grant_purchase(payment)
    db.rollback()  # the caller decides; nothing was committed underneath it
    assert CreditService(db).balance("u1") == 0
    db.add(Payment(id="pay2", user_id="u1", credit_pack_id="k1", credits=50,
                   amount_rials=1, gateway="mock", channel="web"))
    db.flush()
    CreditService(db).grant_purchase(db.get(Payment, "pay2"))
    db.commit()
    assert CreditService(db).balance("u1") == 50
    _in_sync(db)
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_credit_service.py -q -p no:cacheprovider`
Expected: FAIL با `ModuleNotFoundError: No module named 'backend.app.services.billing.credit_service'`.

- [ ] **Step 3: `dialect_insert` را استخراج کنید**

در `backend/app/repositories/billing_repository.py`، قبل از `class BillingRepository` اضافه کنید:

```python
def dialect_insert(db: Session):
    """`ON CONFLICT` is dialect-specific and this app runs on SQLite in dev
    and PostgreSQL in prod, so the construct is chosen per bind rather than
    imported once. Shared by every UPSERT in billing (usage and bamboo)."""
    name = db.get_bind().dialect.name
    if name == "postgresql":
        return pg_insert
    if name == "sqlite":
        return sqlite_insert
    raise RuntimeError(f"billing: unsupported dialect {name!r} for UPSERT")
```

و بدنهٔ متد `_insert` را به یک خط تبدیل کنید (docstring آن را حذف کنید، چون حالا روی تابع است):

```python
    def _insert(self):
        return dialect_insert(self.db)
```

- [ ] **Step 4: `CreditRepository` را بسازید**

`backend/app/repositories/credit_repository.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data access for bamboo: balances, prices and the ledger. Nothing here
commits — CreditService owns every transaction boundary."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.models.billing import CreditBalance, CreditLedgerEntry, FeatureCreditPrice
from backend.app.repositories.billing_repository import dialect_insert


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class CreditRepository:
    def __init__(self, db: Session):
        self.db = db

    def balance(self, user_id: str) -> int:
        value = self.db.execute(
            select(CreditBalance.balance).where(CreditBalance.user_id == user_id)
        ).scalar_one_or_none()
        return int(value or 0)

    def price(self, feature_key: str) -> Optional[int]:
        row = self.db.get(FeatureCreditPrice, feature_key)
        return row.credits if row is not None and row.credits > 0 else None

    def debit(self, user_id: str, amount: int) -> bool:
        """Take `amount` only if it is there: one conditional UPDATE, so two
        racers for the last unit cannot both succeed. False writes nothing."""
        result = self.db.execute(
            update(CreditBalance)
            .where(CreditBalance.user_id == user_id, CreditBalance.balance >= amount)
            .values(balance=CreditBalance.balance - amount, updated_at=_now())
            .execution_options(synchronize_session=False))
        return result.rowcount == 1

    def credit(self, user_id: str, amount: int) -> None:
        now = _now()
        stmt = dialect_insert(self.db)(CreditBalance).values(
            user_id=user_id, balance=amount, updated_at=now)
        stmt = stmt.on_conflict_do_update(
            index_elements=[CreditBalance.user_id],
            set_={"balance": CreditBalance.balance + amount, "updated_at": now})
        self.db.execute(stmt)

    def add_entry(self, **fields) -> CreditLedgerEntry:
        entry = CreditLedgerEntry(**fields)
        self.db.add(entry)
        self.db.flush()
        return entry

    def entry(self, kind: str, ref: str) -> Optional[CreditLedgerEntry]:
        return self.db.execute(
            select(CreditLedgerEntry).where(CreditLedgerEntry.kind == kind,
                                            CreditLedgerEntry.ref == ref)
        ).scalar_one_or_none()

    def ledger_sum(self, user_id: str) -> int:
        return int(self.db.execute(
            select(func.coalesce(func.sum(CreditLedgerEntry.delta), 0))
            .where(CreditLedgerEntry.user_id == user_id)).scalar_one())
```

- [ ] **Step 5: `CreditService` را بسازید**

`backend/app/services/billing/credit_service.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo: the learner-facing name for credits bought without a subscription.

Every change to `credit_balances` and the ledger row that explains it are
written together inside one SAVEPOINT (`begin_nested`). That buys two things:
the balance always equals SUM(ledger.delta), and a failed bamboo write rolls
back only itself — never the caller's own uncommitted work (a job just
enqueued for a feature the free plan locks has nothing committed before the
charge). Which source a charge comes from is EntitlementService's decision,
not this module's.
"""
import logging
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.errors import conflict
from backend.app.models.billing import CreditLedgerEntry, Payment
from backend.app.repositories.credit_repository import CreditRepository

log = logging.getLogger("billing")


class CreditService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = CreditRepository(db)

    def balance(self, user_id: str) -> int:
        return self.repo.balance(user_id)

    def price(self, feature_key: str) -> Optional[int]:
        return self.repo.price(feature_key)

    def ledger_sum(self, user_id: str) -> int:
        return self.repo.ledger_sum(user_id)

    def spend(self, user_id: str, feature_key: str, ref: str, units: int = 1) -> bool:
        """Charge `units` uses of `feature_key`. False — with nothing written —
        when the feature has no bamboo price or the balance cannot cover it.

        `ref` names the unit of work; a refund finds this charge by it. A ref
        charged twice is a caller bug, refused as 409 rather than billed twice.
        """
        price = self.repo.price(feature_key)
        if price is None:
            return False
        cost = price * units
        try:
            with self.db.begin_nested():
                if not self.repo.debit(user_id, cost):
                    return False
                self.repo.add_entry(user_id=user_id, delta=-cost, kind="spend",
                                    feature_key=feature_key, ref=ref)
        except IntegrityError:
            log.error("billing: bamboo ref %s charged twice for user %s", ref, user_id)
            raise conflict("CREDIT_REF_REUSED", "این درخواست قبلاً ثبت شده است.")
        self.db.commit()
        return True

    def refund(self, user_id: str, ref: str) -> bool:
        """Give back what `ref` spent. True when `ref` was a bamboo charge of
        this learner's — including when it was already refunded, which is
        answered, not paid again. False when bamboo never paid for it, so the
        caller refunds its quota counter instead."""
        spend = self.repo.entry("spend", ref)
        if spend is None or spend.user_id != user_id:
            return False
        if self.repo.entry("refund", ref) is not None:
            return True
        amount = -spend.delta
        try:
            with self.db.begin_nested():
                self.repo.credit(user_id, amount)
                self.repo.add_entry(user_id=user_id, delta=amount, kind="refund",
                                    feature_key=spend.feature_key, ref=ref)
        except IntegrityError:
            # A concurrent refund of the same ref won the unique constraint.
            log.warning("billing: bamboo refund for %s was already recorded", ref)
            return True
        self.db.commit()
        return True

    def grant(self, user_id: str, delta: int, note: str) -> CreditLedgerEntry:
        """Staff's manual credit (positive) or correction (negative)."""
        if not isinstance(delta, int) or isinstance(delta, bool) or delta == 0:
            raise ValueError("مقدار باید عدد صحیح غیرصفر باشد.")
        with self.db.begin_nested():
            if delta > 0:
                self.repo.credit(user_id, delta)
            elif not self.repo.debit(user_id, -delta):
                raise ValueError("موجودی بامبوی این کاربر کافی نیست.")
            entry = self.repo.add_entry(user_id=user_id, delta=delta, kind="grant",
                                        note=(note or "")[:200])
        self.db.commit()
        return entry

    def grant_purchase(self, payment: Payment) -> None:
        """Credit a settled pack purchase. Does NOT commit: the caller commits
        it together with `payment.status = "paid"`, the same rule
        `BillingService.activate` follows, so the two can never disagree."""
        credits = payment.credits or 0
        if credits <= 0:
            raise ValueError(f"payment {payment.id} carries no bamboo to credit")
        self.repo.credit(payment.user_id, credits)
        self.repo.add_entry(user_id=payment.user_id, delta=credits, kind="purchase",
                            payment_id=payment.id)
```

- [ ] **Step 6: اجرا کنید و ببینید که پاس می‌شود**

Run: `venv/bin/python -m pytest backend/tests/test_credit_service.py backend/tests/test_billing_repository.py -q -p no:cacheprovider`
Expected: همه PASS.

- [ ] **Step 7: Commit**

```bash
git add backend/app/repositories/billing_repository.py backend/app/repositories/credit_repository.py backend/app/services/billing/credit_service.py backend/tests/test_credit_service.py
git commit -m "feat(billing): CreditService — atomic bamboo debit, idempotent refund, grants"
```

---

### Task 3: انتخاب منبع شارژ در `EntitlementService`

**Files:**
- Modify: `backend/app/services/billing/entitlement_service.py` (کل فایل، کد کامل در زیر)
- Modify: `backend/app/schemas/billing.py` (`MeResponse`)
- Test: `backend/tests/test_paywall_credits.py` (جدید)

**Interfaces:**
- Consumes (از Task 2): `CreditService(db).price/balance/spend/refund`
- Produces:
  - `EntitlementService.consume(user_id, feature_key, amount=1, ref: Optional[str] = None) -> None`
  - `EntitlementService.refund(user_id, feature_key, amount=1, day=None, ref: Optional[str] = None) -> None`
  - `EntitlementService.check(user_id, feature_key) -> None`. بدون تغییر در امضا.
  - `snapshot(user_id)` حالا `{"plan", "features": {key: {..., "credit_price": int|None}}, "credits": {"balance": int}}` برمی‌گرداند.
  - ۴۰۲ برای کاربر بدون اشتراک: `details.credit_price: int|None`، `details.credit_balance: int`.

- [ ] **Step 1: تست شکست‌خورنده را بنویسید**

`backend/tests/test_paywall_credits.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Which source pays: free quota first, then bamboo — and never bamboo for a
subscriber. The refund goes back to whichever source the ledger says paid."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401  generation_jobs (Task 4)
import backend.app.models.billing  # noqa: F401
import backend.app.models.tutor  # noqa: F401  tutor_messages (Task 4)
from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.billing import FeatureCreditPrice, Plan, Subscription
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing.features import FEATURE_LABELS_FA

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"tutor.message": {"daily": 1, "monthly": 10}}))
    s.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    s.add(FeatureCreditPrice(feature_key="adaptive.generate", credits=3))
    s.commit()
    yield s
    s.close()


def _bamboo(db, n):
    CreditService(db).grant("u1", n, "test")


def _balance(db) -> int:
    return CreditService(db).balance("u1")


def _daily(db, key="tutor.message") -> int:
    return BillingRepository(db).used("u1", key, windows.tehran_today())[0]


def _subscribe(db, limits):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(Subscription(user_id="u1", plan_id="pro", status="active",
                        starts_at=now, ends_at=now + timedelta(days=30),
                        plan_key_snapshot="pro", price_rials_snapshot=1,
                        limits_snapshot=limits))
    db.commit()


def test_free_quota_is_spent_before_bamboo(db):
    _bamboo(db, 5)
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    assert (_daily(db), _balance(db)) == (1, 5)
    svc.consume("u1", "tutor.message")
    assert (_daily(db), _balance(db)) == (1, 4)


def test_check_passes_on_bamboo_when_the_quota_is_spent(db):
    _bamboo(db, 1)
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    svc.check("u1", "tutor.message")  # does not raise


def test_a_feature_the_free_plan_locks_opens_with_bamboo_when_priced(db):
    _bamboo(db, 5)
    EntitlementService(db).consume("u1", "adaptive.generate")
    assert _balance(db) == 2


def test_a_locked_feature_without_a_price_stays_locked(db):
    _bamboo(db, 5)
    with pytest.raises(APIError) as err:
        EntitlementService(db).check("u1", "daily_challenge")
    assert err.value.code == "PLAN_REQUIRED"
    assert err.value.details["credit_price"] is None
    assert err.value.details["credit_balance"] == 5
    assert _balance(db) == 5


def test_not_enough_bamboo_is_a_402_that_offers_bamboo(db):
    _bamboo(db, 2)
    with pytest.raises(APIError) as err:
        EntitlementService(db).consume("u1", "adaptive.generate")
    e = err.value
    assert (e.status_code, e.code) == (402, "PLAN_REQUIRED")
    assert e.details["credit_price"] == 3
    assert e.details["credit_balance"] == 2
    assert e.message == "«یادگیری تطبیقی» در پلن رایگان نیست. با ۳ بامبو استفاده کن یا اشتراک بگیر."
    assert _balance(db) == 2


def test_a_spent_quota_with_no_bamboo_keeps_the_quota_details_and_names_bamboo(db):
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    with pytest.raises(APIError) as err:
        svc.consume("u1", "tutor.message")
    e = err.value
    assert e.code == "QUOTA_EXCEEDED"
    assert e.details["scope"] == "daily"
    assert e.details["resets_at"]
    assert e.details["credit_price"] == 1
    assert e.details["credit_balance"] == 0
    # The label comes from the registry, not a literal: the tutor's name is
    # being changed product-wide (همدرس -> پاندرابات) separately from this work.
    label = FEATURE_LABELS_FA["tutor.message"]
    assert e.message == f"سهمیهٔ «{label}» برای امروز تمام شد. با ۱ بامبو ادامه بده یا اشتراک بگیر."
    assert _daily(db) == 1


def test_a_subscriber_never_spends_bamboo_and_is_never_offered_it(db):
    _bamboo(db, 5)
    _subscribe(db, {"tutor.message": {"daily": 1, "monthly": 10}})
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    with pytest.raises(APIError) as err:
        svc.consume("u1", "tutor.message")
    assert "credit_price" not in err.value.details
    assert "بامبو" not in err.value.message
    with pytest.raises(APIError):
        svc.check("u1", "adaptive.generate")
    assert _balance(db) == 5


def test_refund_by_ref_returns_bamboo_not_quota(db):
    _bamboo(db, 5)
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message", ref="q1")    # quota
    svc.consume("u1", "tutor.message", ref="b1")    # bamboo
    svc.refund("u1", "tutor.message", ref="b1")
    assert (_daily(db), _balance(db)) == (1, 5)
    svc.refund("u1", "tutor.message", ref="b1")     # again: nothing more
    assert (_daily(db), _balance(db)) == (1, 5)
    svc.refund("u1", "tutor.message", ref="q1")     # quota-paid ref -> counter
    assert (_daily(db), _balance(db)) == (0, 5)


def test_refund_follows_the_ledger_even_after_subscribing(db):
    """Review Focus #4: the source is read from the ledger, not from who the
    learner is at refund time."""
    _bamboo(db, 5)
    svc = EntitlementService(db)
    svc.consume("u1", "adaptive.generate", ref="job:1")
    _subscribe(db, {"adaptive.generate": {"daily": 5, "monthly": 50}})
    svc.refund("u1", "adaptive.generate", ref="job:1")
    assert _balance(db) == 5


def test_snapshot_reports_balance_and_prices(db):
    _bamboo(db, 4)
    snap = EntitlementService(db).snapshot("u1")
    assert snap["credits"] == {"balance": 4}
    assert snap["features"]["tutor.message"]["credit_price"] == 1
    assert snap["features"]["adaptive.generate"] == {
        "locked": True, "label_fa": "یادگیری تطبیقی", "credit_price": 3}
    assert snap["features"]["daily_challenge"]["credit_price"] is None


def test_snapshot_shows_a_subscriber_no_bamboo_prices(db):
    _subscribe(db, {"tutor.message": {"daily": 5, "monthly": 50}})
    snap = EntitlementService(db).snapshot("u1")
    assert all(f["credit_price"] is None for f in snap["features"].values())
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_paywall_credits.py -q -p no:cacheprovider`
Expected: FAIL. مثلاً `TypeError: consume() got an unexpected keyword argument 'ref'` یا `KeyError: 'credits'`.

- [ ] **Step 3: `entitlement_service.py` را بازنویسی کنید**

کل فایل `backend/app/services/billing/entitlement_service.py` را با این کد جایگزین کنید. `plan_label` بدون تغییر است. بخش «latest reset» و توضیح همزمانی از نسخهٔ فعلی حفظ شده‌اند.

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Who may use what, how much of it is left, and who pays for it.

Two read paths for caps, and only two. A learner with a live subscription reads
that subscription's `limits_snapshot`, so a plan edited in the panel cannot
shrink what they already paid for. A learner without one reads the *live* free
plan row, because they have no subscription to snapshot — which is also what
makes free-tier tuning in the panel take effect immediately.

Bamboo (`CreditService`) is the second way past a wall, and only for a learner
WITHOUT a subscription: their free quota is spent first, then bamboo. A
subscriber never spends bamboo and is never offered it (the pay-as-you-go
spec's product rule).
"""
import logging
from datetime import date
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from backend.app.errors import APIError, plan_required, quota_exceeded
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.features import FEATURE_KEYS, FEATURE_LABELS_FA

log = logging.getLogger("billing")

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _fa(n: int) -> str:
    return str(n).translate(_FA_DIGITS)


class EntitlementService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = BillingRepository(db)

    # ---- plan resolution -------------------------------------------------
    def _resolve(self, user_id: str) -> tuple[bool, dict]:
        """`(subscribed, limits)`: whether a live subscription governs this
        learner, and the caps that apply to them."""
        sub = self.repo.active_subscription(user_id)
        if sub is not None:
            return True, sub.limits_snapshot or {}
        free = self.repo.free_plan()
        if free is None:
            # Seeding runs in init_db, so this means a broken deployment rather
            # than a new user. Locking everything is the safe read.
            log.error("billing: no free plan row — everything is locked")
            return False, {}
        return False, free.limits or {}

    def limits_for(self, user_id: str) -> dict:
        return self._resolve(user_id)[1]

    def plan_label(self, user_id: str) -> dict:
        sub = self.repo.active_subscription(user_id)
        if sub is not None:
            plan = self.repo.plan_by_id(sub.plan_id)
            return {"key": sub.plan_key_snapshot,
                    "title_fa": plan.title_fa if plan else sub.plan_key_snapshot,
                    "ends_at": sub.ends_at.isoformat()}
        free = self.repo.free_plan()
        if free is None:
            # Same broken-deployment condition as limits_for — log it here too
            # rather than let this path fail silently with a bare "—".
            log.error("billing: no free plan row — plan_label has nothing to report")
        return {"key": free.key if free else None,
                "title_fa": free.title_fa if free else "—",
                "ends_at": None}

    # ---- checks ----------------------------------------------------------
    @staticmethod
    def _validate(feature_key: str) -> None:
        if feature_key not in FEATURE_KEYS:
            raise ValueError(f"unknown feature key: {feature_key!r}")

    def _quota_wall(self, user_id: str, feature_key: str,
                    caps: Optional[dict]) -> Optional[APIError]:
        """The 402 these caps raise right now, or None when there is room."""
        label = FEATURE_LABELS_FA[feature_key]
        if caps is None:
            return plan_required(
                f"«{label}» در پلن فعلی شما نیست. برای استفاده، پلن خود را ارتقا دهید.",
                {"feature": feature_key})

        day = windows.tehran_today()
        daily_used, monthly_used = self.repo.used(user_id, feature_key, day)
        exceeded = []
        for scope, used, reset in (
            ("daily", daily_used, windows.next_daily_reset),
            ("monthly", monthly_used, windows.next_monthly_reset),
        ):
            limit = caps.get(scope)
            if limit is None:
                continue
            if used >= limit:
                exceeded.append((scope, used, limit, reset()))
        if not exceeded:
            return None

        # Declaration order (daily, then monthly) is not binding order.
        # When both windows are spent in the same call, the daily counter
        # resets first but the learner stays locked out by the monthly one
        # right after — reporting the first-exceeded scope would tell them
        # "back tomorrow" when the real wait is weeks away. Report whichever
        # reset is *latest*: that is the constraint actually governing when
        # access returns. Monthly's reset is never earlier than daily's, so
        # this always resolves to monthly when both are exceeded — except on
        # the last day of the Jalali month, where the two instants coincide
        # exactly; the `e[0] == "monthly"` tiebreaker makes that case
        # deterministic too, rather than leaving it to declaration order.
        scope, used, limit, resets_at = max(
            exceeded, key=lambda e: (e[3], e[0] == "monthly"))
        period = "امروز" if scope == "daily" else "این ماه"
        return quota_exceeded(
            f"سهمیهٔ «{label}» برای {period} تمام شد. "
            f"برای ادامه، پلن خود را ارتقا دهید.",
            {"feature": feature_key, "scope": scope, "limit": limit,
             "used": used, "resets_at": resets_at.isoformat()})

    @staticmethod
    def _offer_bamboo(wall: APIError, feature_key: str, price: Optional[int],
                      balance: int) -> APIError:
        """The same wall, telling a learner without a subscription what bamboo
        would cost here. The code is unchanged so existing clients keep working."""
        details = {**wall.details, "credit_price": price, "credit_balance": balance}
        message = wall.message
        if price is not None:
            label = FEATURE_LABELS_FA[feature_key]
            if wall.code == "PLAN_REQUIRED":
                message = (f"«{label}» در پلن رایگان نیست. "
                           f"با {_fa(price)} بامبو استفاده کن یا اشتراک بگیر.")
            else:
                period = "امروز" if details.get("scope") == "daily" else "این ماه"
                message = (f"سهمیهٔ «{label}» برای {period} تمام شد. "
                           f"با {_fa(price)} بامبو ادامه بده یا اشتراک بگیر.")
        return APIError(wall.status_code, wall.code, message, details)

    def check(self, user_id: str, feature_key: str) -> None:
        """Raise a 402 unless the quota has room or — without a subscription —
        the bamboo balance covers one use."""
        self._validate(feature_key)
        subscribed, limits = self._resolve(user_id)
        wall = self._quota_wall(user_id, feature_key, limits.get(feature_key))
        if wall is None:
            return
        if subscribed:
            raise wall
        credits = CreditService(self.db)
        price = credits.price(feature_key)
        balance = credits.balance(user_id)
        if price is not None and balance >= price:
            return
        raise self._offer_bamboo(wall, feature_key, price, balance)

    def _charge_quota(self, user_id: str, feature_key: str, caps: dict,
                      amount: int) -> Optional[str]:
        """Charge first, then compare the result to the cap. None when it fit;
        otherwise the scope that overran, with the counter already restored.

        `check()` followed by `repo.bump()` would be read-then-write: N
        concurrent requests against a cap of 1 could all read 0 and all
        proceed. `bump()`'s UPSERT is the atomic step, so it goes first.

        `bump()` commits internally, so the restore below is a COMPENSATING
        decrement, not a rollback; its floor-at-zero keeps that safe against a
        concurrent refund. The DAILY scope is exact. The MONTHLY scope is a SUM
        re-read after the daily write, so two racers can each see the other's
        write and both back out — over-denying, never over-granting.
        """
        day = windows.tehran_today()
        new_daily = self.repo.bump(user_id, feature_key, day, amount)
        daily_limit = caps.get("daily")
        if daily_limit is not None and new_daily > daily_limit:
            self.repo.bump(user_id, feature_key, day, -amount)
            return "daily"
        monthly_limit = caps.get("monthly")
        if monthly_limit is not None:
            _, monthly_used = self.repo.used(user_id, feature_key, day)
            if monthly_used > monthly_limit:
                self.repo.bump(user_id, feature_key, day, -amount)
                return "monthly"
        return None

    def consume(self, user_id: str, feature_key: str, amount: int = 1,
                ref: Optional[str] = None) -> None:
        """Charge one use, after the work succeeded: the quota when it has
        room, else — only without a subscription — bamboo.

        `ref` names this unit of work so a later `refund(ref=...)` can find
        which source paid. Callers that never refund may omit it.

        On a refusal the error is not raised inline: `check()` re-reads both
        scopes fresh and reports the latest reset (see `_quota_wall`), plus
        the bamboo offer. `POST /api/roadmaps/generate/stream` and the tutor
        stream route charge with no `gate()` pre-check, so this report is the
        only one their learners see.
        """
        self._validate(feature_key)
        subscribed, limits = self._resolve(user_id)
        caps = limits.get(feature_key)
        over = None
        if caps is not None:
            over = self._charge_quota(user_id, feature_key, caps, amount)
            if over is None:
                return
        if not subscribed and CreditService(self.db).spend(
                user_id, feature_key, ref or str(uuid4()), units=amount):
            return
        self.check(user_id, feature_key)
        raise self._fallback_wall(feature_key, caps, over)

    @staticmethod
    def _fallback_wall(feature_key: str, caps: Optional[dict],
                       over: Optional[str]) -> APIError:
        """Defensive only: `check()` above must raise after a refused charge,
        because the restored state is exactly the one that refused it. It may
        not for `amount > 1` straddling a cap, or when a concurrent purchase
        lands in between — an unpaid use must not silently succeed then."""
        label = FEATURE_LABELS_FA[feature_key]
        if caps is None or over is None:
            return plan_required(
                f"«{label}» در پلن فعلی شما نیست. برای استفاده، پلن خود را ارتقا دهید.",
                {"feature": feature_key})
        limit = caps.get(over)
        resets_at = (windows.next_daily_reset() if over == "daily"
                     else windows.next_monthly_reset())
        period = "امروز" if over == "daily" else "این ماه"
        return quota_exceeded(
            f"سهمیهٔ «{label}» برای {period} تمام شد. برای ادامه، پلن خود را ارتقا دهید.",
            {"feature": feature_key, "scope": over, "limit": limit,
             "used": limit, "resets_at": resets_at.isoformat()})

    def refund(self, user_id: str, feature_key: str, amount: int = 1,
               day: Optional[date] = None, ref: Optional[str] = None) -> None:
        """Give back a unit to whichever source paid for it.

        With `ref`, the ledger answers: a bamboo charge goes back as bamboo
        (once, however often this is called). Otherwise — or when bamboo never
        paid for `ref` — the quota counter of `day` is decremented. `day` is
        the Tehran date the charge landed on, not today: a job enqueued before
        local midnight and failing after it would otherwise credit the wrong
        counter.
        """
        self._validate(feature_key)
        if ref is not None and CreditService(self.db).refund(user_id, ref):
            return
        self.repo.bump(user_id, feature_key, day or windows.tehran_today(), -amount)

    # ---- reporting -------------------------------------------------------
    def snapshot(self, user_id: str) -> dict:
        """What `GET /billing/me` returns: enough for the UI to show a lock
        *before* the learner walks into a 402. A subscriber is shown no bamboo
        price, because bamboo is never spent while subscribed."""
        subscribed, limits = self._resolve(user_id)
        credits = CreditService(self.db)
        day = windows.tehran_today()
        features = {}
        for key in sorted(FEATURE_KEYS):
            price = None if subscribed else credits.price(key)
            caps = limits.get(key)
            if caps is None:
                features[key] = {"locked": True, "label_fa": FEATURE_LABELS_FA[key],
                                 "credit_price": price}
                continue
            daily_used, monthly_used = self.repo.used(user_id, key, day)
            features[key] = {
                "locked": False,
                "label_fa": FEATURE_LABELS_FA[key],
                "daily": {"limit": caps.get("daily"), "used": daily_used},
                "monthly": {"limit": caps.get("monthly"), "used": monthly_used},
                "credit_price": price,
            }
        return {"plan": self.plan_label(user_id), "features": features,
                "credits": {"balance": credits.balance(user_id)}}
```

- [ ] **Step 4: `MeResponse` را به‌روز کنید**

در `backend/app/schemas/billing.py`:

```python
class MeResponse(BaseModel):
    plan: dict
    features: dict
    credits: dict
```

- [ ] **Step 5: تست‌های جدید و قدیمی را اجرا کنید**

Run: `venv/bin/python -m pytest backend/tests/test_paywall_credits.py -q -p no:cacheprovider`
Expected: همه PASS.

Run: `venv/bin/python -m pytest backend/tests -q -p no:cacheprovider -k "billing or paywall or entitlement or tutor or adaptive"`
Expected: تنها شکست‌ها همان‌هایی هستند که در پیوست الف آمده‌اند. هیچ شکست جدیدی نباید باشد. تست‌های `test_entitlement_service.py` باید بدون تغییر پاس شوند.

- [ ] **Step 6: Commit**

```bash
git add backend/app/services/billing/entitlement_service.py backend/app/schemas/billing.py backend/tests/test_paywall_credits.py
git commit -m "feat(billing): spend bamboo after the free quota, refund by ref, offer bamboo in 402"
```

---

### Task 4: `ref` در سه محل بازگشت

**Files:**
- Modify: `backend/app/api/routes/tutor.py` (`_build_roadmap_and_refund_on_failure`، `accept_roadmap`، و route استریم پیام حدود خط ۳۱۰)
- Modify: `backend/app/api/routes/adaptive_learning.py` (دو `consume` که بعد از `queue.enqueue` هستند: `generate_roadmap` حدود خط ۲۰۲ و `lesson_stage` حدود خط ۲۹۵)
- Modify: `backend/app/workers/adaptive_jobs.py` (`_refund_reserved_unit`)
- Test: `backend/tests/test_paywall_credits.py` (اضافه کردن تست)، `backend/tests/test_tutor.py` (اضافه کردن یک تست)

**Interfaces:**
- Consumes (از Task 3): `consume(..., ref=)`، `refund(..., ref=)`
- Produces: قرارداد `ref`ها:
  - `f"tutor-stream:{uuid4()}"`
  - `f"accept-roadmap:{uuid4()}"`
  - `f"job:{job.id}"`

- [ ] **Step 1: تست‌های شکست‌خورنده را بنویسید**

به انتهای `backend/tests/test_paywall_credits.py` اضافه کنید:

```python
def test_a_failed_adaptive_job_paid_with_bamboo_gets_its_bamboo_back(db, monkeypatch):
    """The worker's refund must find the bamboo charge by the job's ref."""
    from backend.app.services.generation_queue import GenerationQueue
    from backend.app.workers import adaptive_jobs as jobs_mod

    _bamboo(db, 5)
    job, created = GenerationQueue(db, rq_queue=None).enqueue(
        "roadmap", "u1", "s1", "bamboo-worker-key", {})
    assert created
    EntitlementService(db).consume("u1", "adaptive.generate", ref=f"job:{job.id}")
    assert _balance(db) == 2

    def _boom(*a, **k):
        raise RuntimeError("planner exploded")

    monkeypatch.setattr(jobs_mod, "SessionLocal", lambda: db)
    monkeypatch.setattr(jobs_mod, "_HANDLERS", {"roadmap": _boom})
    jobs_mod.run_generation_job(job.id)
    jobs_mod.run_generation_job(job.id)  # a retried failure refunds nothing more

    assert _balance(db) == 5
    assert _daily(db, "adaptive.generate") == 0


def test_a_failed_roadmap_build_paid_with_bamboo_gets_its_bamboo_back(db, monkeypatch):
    from types import SimpleNamespace
    import backend.app.api.routes.tutor as tutor_mod

    db.add(FeatureCreditPrice(feature_key="roadmap.generate", credits=2))
    db.commit()
    _bamboo(db, 5)
    EntitlementService(db).consume("u1", "roadmap.generate", ref="accept-roadmap:r1")
    assert _balance(db) == 3

    monkeypatch.setattr(tutor_mod, "SessionLocal", lambda: db)
    monkeypatch.setattr(tutor_mod.TutorRepository, "get_message",
                        lambda self, mid: SimpleNamespace(roadmap_suggestion_status="failed"))
    build_svc = SimpleNamespace(_build_roadmap=lambda *a: None)
    tutor_mod._build_roadmap_and_refund_on_failure(
        build_svc, "m1", "u1", "عنوان", "شیمی", windows.tehran_today(), "accept-roadmap:r1")

    assert _balance(db) == 3 + 2
```

> اگر `run_generation_job` یک job را که یک بار `failed` شده دوباره اجرا نمی‌کند، خط دوم `run_generation_job` همچنان باید بی‌اثر بماند و تست پاس شود. هدفش نشان دادن این است که بازگشت دوبارهٔ همان `ref` چیزی به بامبو اضافه نمی‌کند.

به `backend/tests/test_tutor.py`، بعد از `test_a_failed_stream_gives_the_message_credit_back`، اضافه کنید:

```python
def test_a_failed_stream_paid_with_bamboo_gives_the_bamboo_back(monkeypatch):
    """Same rule as the quota refund above, when bamboo paid: the stream's
    charge ref leads the refund back to bamboo, not to the quota counter."""
    from ai.rag.clients import StreamIncomplete
    from backend.app.models.billing import FeatureCreditPrice
    from backend.app.services.billing.credit_service import CreditService

    def _half(self, subject, text, role="student", history=None,
              plan=None, original_text=None, **_kw):
        def _g():
            yield "نیمه "
            raise StreamIncomplete("length")
        return ({"grounding_status": "grounded", "sources": [],
                 "evidence": {"sources": [{"content": "x"}]}}, _g())
    monkeypatch.setattr(TutorRagService, "generate_reply_stream", _half)
    h = _auth(_login())
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    db = _TestSession()
    free = db.query(Plan).filter_by(key="free").one()
    free.limits = {k: v for k, v in free.limits.items() if k != "tutor.message"}
    db.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    db.commit()
    CreditService(db).grant(uid, 3, "test")
    db.close()

    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    assert "INCOMPLETE_ANSWER" in _stream(h, sid)

    db = _TestSession()
    try:
        assert CreditService(db).balance(uid) == 3
    finally:
        db.close()
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_paywall_credits.py backend/tests/test_tutor.py::test_a_failed_stream_paid_with_bamboo_gives_the_bamboo_back -q -p no:cacheprovider`
Expected: سه تست جدید FAIL می‌شوند. موجودی برنمی‌گردد (مثلاً `assert 2 == 5`)، یا `_build_roadmap_and_refund_on_failure` با ۷ آرگومان `TypeError` می‌دهد.

- [ ] **Step 3: tutor.py را تغییر دهید**

در `backend/app/api/routes/tutor.py`، `from uuid import uuid4` را به importها اضافه کنید (اگر نیست، همراه با `from typing import Optional`).

امضا و بازگشت `_build_roadmap_and_refund_on_failure`:

```python
def _build_roadmap_and_refund_on_failure(build_svc, message_id, user_id, title, subject,
                                         charge_day, charge_ref: Optional[str] = None) -> None:
```

یک جمله به docstring آن اضافه کنید: `charge_ref` is the ref `accept_roadmap` charged with; it is what sends a bamboo charge back to bamboo. خط refund داخلش:

```python
            EntitlementService(db).refund(user_id, billing_features.ROADMAP_GENERATE,
                                          day=charge_day, ref=charge_ref)
```

در `accept_roadmap`:

```python
    charge_day = billing_windows.tehran_today()
    # Per attempt, not per message: a suggestion whose build failed can be
    # accepted again, and a message-derived ref would then collide.
    charge_ref = f"accept-roadmap:{uuid4()}"
    background_tasks.add_task(
        _build_roadmap_and_refund_on_failure, build_svc, mid, user.id, title, subject,
        charge_day, charge_ref)
    # (keep the existing comment block above consume)
    billing.consume(user.id, billing_features.ROADMAP_GENERATE, ref=charge_ref)
```

در route استریم پیام:

```python
    charge_ref = f"tutor-stream:{uuid4()}"
    billing.consume(user.id, billing_features.TUTOR_MESSAGE, ref=charge_ref)
    # Captured at charge time: a stream that fails after local midnight must
    # refund the day it was charged on (see EntitlementService.refund).
    charge_day = billing_windows.tehran_today()
    gen = _service(db).post_message_stream(
        user, session_id, req.text, background_tasks=background_tasks)

    def _refund():
        billing.refund(user.id, billing_features.TUTOR_MESSAGE, day=charge_day,
                       ref=charge_ref)
```

- [ ] **Step 4: adaptive_learning.py و adaptive_jobs.py را تغییر دهید**

در `backend/app/api/routes/adaptive_learning.py`، فقط در دو جایی که `consume` داخل `if created and job.status != "failed":` است:

```python
        billing.consume(user.id, billing_features.ADAPTIVE_GENERATE, ref=f"job:{job.id}")
```

(`consume` در `start_diagnostic` بازگشت ندارد و بدون تغییر می‌ماند.)

در `backend/app/workers/adaptive_jobs.py`، داخل `_refund_reserved_unit`:

```python
        EntitlementService(db).refund(job.owner_id, billing_features.ADAPTIVE_GENERATE,
                                      day=charge_day, ref=f"job:{job.id}")
```

یک جمله به docstring آن اضافه کنید: The ref is the one the enqueuing route charged with (`job:{id}`), so a unit paid with bamboo returns as bamboo.

- [ ] **Step 5: اجرا کنید و ببینید که پاس می‌شود**

Run: `venv/bin/python -m pytest backend/tests/test_paywall_credits.py backend/tests/test_paywall_adaptive.py backend/tests/test_paywall_tutor_roadmap.py backend/tests/test_tutor.py -q -p no:cacheprovider`
Expected: همه PASS، به‌جز شکست‌های `test_tutor.py` که در پیوست الف آمده‌اند.

- [ ] **Step 6: Commit**

```bash
git add backend/app/api/routes/tutor.py backend/app/api/routes/adaptive_learning.py backend/app/workers/adaptive_jobs.py backend/tests/test_paywall_credits.py backend/tests/test_tutor.py
git commit -m "feat(billing): charge refs so failed work refunds bamboo to bamboo"
```

---

### Task 5: خرید بستهٔ بامبو (checkout، `settle`، callback)

**Files:**
- Modify: `backend/app/schemas/billing.py`
- Modify: `backend/app/repositories/billing_repository.py` (دو کوئری بسته)
- Modify: `backend/app/services/billing/billing_service.py` (`_redirect_checkout`، `checkout_pack`، `settle`، و یک guard در `verify_store_purchase`)
- Modify: `backend/app/api/routes/billing.py`
- Test: `backend/tests/test_billing_credit_packs.py` (جدید)

**Interfaces:**
- Consumes:
  - از Task 1: `CreditPack`، `Payment.credit_pack_id/credits`
  - از Task 2: `CreditService.grant_purchase`
- Produces:
  - `POST /api/app/billing/checkout` با بدنهٔ `{credit_pack_id, channel}`
  - `GET /plans` فیلد `credit_packs: [{id, key, title_fa, credits, price_rials}]` را هم برمی‌گرداند.
  - redirect ِ callback برای بستهٔ پرداخت‌شده `.../app/plans/callback?status=paid&credits=N` است.
  - `BillingService.settle(payment, ends_at=None) -> None`

- [ ] **Step 1: تست شکست‌خورنده را بنویسید**

`backend/tests/test_billing_credit_packs.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Buying bamboo end to end, against the mock gateway."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.models.billing import (
    CreditLedgerEntry, CreditPack, Payment, Plan, Subscription)

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "PAYMENT_GATEWAY", "mock")
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
                limits={"tutor.message": {"daily": 2, "monthly": 10}}))
    db.add(CreditPack(id="b50", key="bamboo-50", title_fa="۵۰ بامبو", credits=50,
                      price_rials=200_000, sort_order=1))
    db.add(CreditPack(id="b10", key="bamboo-10", title_fa="۱۰ بامبو", credits=10,
                      price_rials=50_000, sort_order=0))
    db.add(CreditPack(id="old", key="bamboo-old", title_fa="قدیمی", credits=5,
                      price_rials=1, is_archived=True))
    db.commit()
    db.close()
    yield


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _checkout(auth, pack_id="b50"):
    return client.post("/api/app/billing/checkout",
                       json={"credit_pack_id": pack_id, "channel": "web"}, headers=auth)


def _ref() -> str:
    db = _Session()
    try:
        return db.query(Payment).order_by(Payment.created_at.desc()).first().gateway_ref
    finally:
        db.close()


def _callback(ref, **params):
    return client.get("/api/app/billing/callback/mock",
                      params={"result": "ok", "ref": ref, **params}, follow_redirects=False)


def _balance(auth) -> int:
    return client.get("/api/app/billing/me", headers=auth).json()["credits"]["balance"]


def test_plans_lists_live_packs_in_order_on_the_web():
    packs = client.get("/api/app/billing/plans?channel=web", headers=_auth()).json()["credit_packs"]
    assert [p["id"] for p in packs] == ["b10", "b50"]
    assert packs[1] == {"id": "b50", "key": "bamboo-50", "title_fa": "۵۰ بامبو",
                        "credits": 50, "price_rials": 200_000}


def test_a_store_channel_sells_no_bamboo_in_phase_one():
    for channel in ("bazaar", "myket"):
        body = client.get(f"/api/app/billing/plans?channel={channel}", headers=_auth()).json()
        assert body["credit_packs"] == []


def test_buying_a_pack_credits_bamboo_and_no_subscription():
    auth = _auth()
    assert _checkout(auth).status_code == 200
    res = _callback(_ref())
    assert res.status_code == 303
    assert res.headers["location"].endswith("/app/plans/callback?status=paid&credits=50")
    assert _balance(auth) == 50
    me = client.get("/api/app/billing/me", headers=auth).json()
    assert me["plan"]["key"] == "free"
    db = _Session()
    try:
        assert db.query(Subscription).count() == 0
        payment = db.query(Payment).one()
        assert (payment.status, payment.plan_id, payment.credits) == ("paid", None, 50)
    finally:
        db.close()


def test_a_replayed_callback_credits_once():
    auth = _auth()
    _checkout(auth)
    ref = _ref()
    _callback(ref)
    _callback(ref)
    assert _balance(auth) == 50
    db = _Session()
    try:
        assert db.query(CreditLedgerEntry).filter_by(kind="purchase").count() == 1
    finally:
        db.close()


def test_a_cancelled_payment_credits_nothing():
    auth = _auth()
    _checkout(auth)
    res = client.get("/api/app/billing/callback/mock",
                     params={"result": "cancel", "ref": _ref()}, follow_redirects=False)
    assert res.headers["location"].endswith("status=failed")
    assert _balance(auth) == 0


def test_a_wrong_amount_credits_nothing():
    auth = _auth()
    _checkout(auth)
    _callback(_ref(), amount=1)
    assert _balance(auth) == 0


def test_editing_the_pack_after_checkout_does_not_change_the_order():
    auth = _auth()
    _checkout(auth)
    db = _Session()
    db.get(CreditPack, "b50").credits = 999
    db.commit()
    db.close()
    _callback(_ref())
    assert _balance(auth) == 50


def test_checkout_needs_exactly_one_of_plan_and_pack():
    auth = _auth()
    both = client.post("/api/app/billing/checkout",
                       json={"plan_id": "free1", "credit_pack_id": "b50"}, headers=auth)
    neither = client.post("/api/app/billing/checkout", json={"channel": "web"}, headers=auth)
    assert both.status_code == 400
    assert neither.status_code == 400


def test_an_archived_or_unknown_pack_is_not_for_sale():
    auth = _auth()
    assert _checkout(auth, "old").status_code == 404
    assert _checkout(auth, "nope").status_code == 404


def test_a_store_channel_cannot_check_out_a_pack(monkeypatch):
    monkeypatch.setattr(settings, "MYKET_ACCESS_TOKEN", "token")
    res = client.post("/api/app/billing/checkout",
                      json={"credit_pack_id": "b50", "channel": "myket"}, headers=_auth())
    assert res.status_code == 400
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_billing_credit_packs.py -q -p no:cacheprovider`
Expected: FAIL. مثلاً `KeyError: 'credit_packs'`، یا ۴۰۰ برای checkout بسته چون `plan_id` اجباری است.

- [ ] **Step 3: schemas**

در `backend/app/schemas/billing.py`، `model_validator` را به import pydantic اضافه کنید و این‌ها را تغییر یا اضافه کنید:

```python
class CreditPackOut(BaseModel):
    id: str
    key: str
    title_fa: str
    credits: int
    price_rials: int


class PlansResponse(BaseModel):
    plans: list[PlanOut]
    credit_packs: list[CreditPackOut] = Field(default_factory=list)
    gateways: list[str]


class CheckoutRequest(BaseModel):
    """Buys exactly one thing: a plan or a bamboo pack."""
    plan_id: Optional[str] = None
    credit_pack_id: Optional[str] = None
    channel: str = Field(default="web")

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.plan_id is None) == (self.credit_pack_id is None):
            raise ValueError("دقیقاً یکی از plan_id یا credit_pack_id لازم است.")
        return self
```

- [ ] **Step 4: repository**

در `backend/app/repositories/billing_repository.py`، `CreditPack` را به import مدل‌ها اضافه کنید و در بخش plans:

```python
    def credit_pack_by_id(self, pack_id: str) -> Optional[CreditPack]:
        return self.db.get(CreditPack, pack_id)

    def purchasable_credit_packs(self) -> list[CreditPack]:
        return list(self.db.execute(
            select(CreditPack).where(CreditPack.is_archived.is_(False))
            .order_by(CreditPack.sort_order, CreditPack.price_rials)).scalars())
```

- [ ] **Step 5: BillingService**

در `backend/app/services/billing/billing_service.py`:

۱) `from backend.app.services.billing.credit_service import CreditService` را import کنید.

۲) در `checkout`، از کامنت «`available_gateways` is only a channel policy filter…» تا `return payment, started.redirect_url` را به یک متد جدید `_redirect_checkout` منتقل کنید. کامنت‌ها را کلمه‌به‌کلمه نگه دارید و `Payment(...)` را با `**fields` بسازید:

```python
    def _redirect_checkout(self, name: str, **fields) -> tuple[Payment, str]:
        """Open a pending Payment at a redirect gateway and hand back where to
        send the learner. Shared by plan and bamboo checkouts; `fields` is
        what the Payment buys (plan_id, or credit_pack_id + credits) and its
        snapshot `amount_rials`."""
        # (moved verbatim) `available_gateways` is only a channel policy filter ...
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

        # (moved verbatim) `start()` can still fail broadly once the row exists ...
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
```

و آخر `checkout` بعد از شاخهٔ store:

```python
        return self._redirect_checkout(
            name, user_id=user_id, plan_id=plan.id, channel=channel,
            # snapshot: editing the plan later must not rewrite what this
            # learner was asked to pay
            amount_rials=plan.price_rials)
```

۳) متد جدید، بعد از `checkout`:

```python
    def checkout_pack(self, user_id: str, pack_id: str,
                      channel: str) -> tuple[Payment, str]:
        pack = self.repo.credit_pack_by_id(pack_id)
        if pack is None or pack.is_archived:
            raise not_found("CREDIT_PACK_NOT_FOUND", "این بستهٔ بامبو پیدا نشد.")
        allowed = gateways.available_gateways(channel)
        if not allowed:
            raise bad_request("پرداخت از این نسخه فعلاً در دسترس نیست.")
        name = allowed[0]
        if name in gateways.STORE_GATEWAYS:
            # Phase 1 sells bamboo through the web gateway only; the stores'
            # consumable flows are phases 2 and 3 of the pay-as-you-go spec.
            raise bad_request("خرید بامبو از این نسخه هنوز ممکن نیست.")
        return self._redirect_checkout(
            name, user_id=user_id, credit_pack_id=pack.id, channel=channel,
            # Both snapshotted: what this order costs and what it delivers.
            amount_rials=pack.price_rials, credits=pack.credits)
```

۴) متد `settle`، قبل از `activate`:

```python
    def settle(self, payment: Payment, ends_at: Optional[datetime] = None) -> None:
        """Turn a verified payment into what it bought: bamboo for a pack, a
        subscription for a plan. Does not commit — the caller commits this
        together with the Payment, for the reason given at the call site in
        `handle_callback`."""
        if payment.credit_pack_id:
            CreditService(self.db).grant_purchase(payment)
        else:
            sub = self.activate(payment, ends_at=ends_at)
            payment.subscription_id = sub.id
        payment.status = "paid"
```

۵) در `handle_callback`، این سه خط آخر:

```python
        sub = self.activate(payment)
        payment.status = "paid"
        payment.subscription_id = sub.id
        self.db.commit()
```

می‌شوند (کامنت بالایشان بماند و «`activate()`» در آن به «`settle()`» تغییر کند):

```python
        self.settle(payment)
        self.db.commit()
```

۶) در `verify_store_purchase`، خط `plan = self.repo.plan_by_id(payment.plan_id)` می‌شود:

```python
        # A bamboo order never reaches a store in phase 1 (checkout_pack refuses
        # store channels), and a pack is not a plan: refuse it as a mismatch.
        plan = self.repo.plan_by_id(payment.plan_id) if payment.plan_id else None
```

- [ ] **Step 6: routes**

در `backend/app/api/routes/billing.py`، `CreditPackOut` را import کنید.

`list_plans`:

```python
    repo = BillingRepository(db)
    plans = repo.purchasable_plans()
    # Phase 1 sells bamboo on the web only; a store channel gets none rather
    # than a buy button whose checkout can only answer 400.
    packs = [] if channel in gateways.STORE_CHANNELS else repo.purchasable_credit_packs()
    if channel in gateways.STORE_CHANNELS:
        # A store sells only what its console defines: a plan with no SKU
        # there would show a buy button whose checkout can only answer 400.
        plans = [p for p in plans if (p.gateway_skus or {}).get(channel)]
    return PlansResponse(
        plans=[PlanOut(id=p.id, key=p.key, title_fa=p.title_fa,
                       price_rials=p.price_rials, duration_days=p.duration_days,
                       limits=p.limits or {}) for p in plans],
        credit_packs=[CreditPackOut(id=k.id, key=k.key, title_fa=k.title_fa,
                                    credits=k.credits, price_rials=k.price_rials)
                      for k in packs],
        gateways=gateways.available_gateways(channel))
```

`checkout`:

```python
    svc = BillingService(db)
    if req.credit_pack_id is not None:
        payment, redirect_url = svc.checkout_pack(user.id, req.credit_pack_id, req.channel)
    else:
        payment, redirect_url = svc.checkout(user.id, req.plan_id, req.channel)
    return CheckoutResponse(payment_id=payment.id, redirect_url=redirect_url)
```

`callback`:

```python
    query = f"status={payment.status}"
    if payment.credit_pack_id and payment.status == "paid":
        query += f"&credits={payment.credits}"
    return RedirectResponse(url=f"{base}/app/plans/callback?{query}", status_code=303)
```

- [ ] **Step 7: اجرا کنید و ببینید که پاس می‌شود**

Run: `venv/bin/python -m pytest backend/tests/test_billing_credit_packs.py backend/tests/test_billing_api.py backend/tests/test_billing_bazaar.py backend/tests/test_billing_myket.py backend/tests/test_billing_route_coverage.py -q -p no:cacheprovider`
Expected: همه PASS، به‌جز `test_no_admin_routes_exist_unclassified` (پیوست الف).

- [ ] **Step 8: Commit**

```bash
git add backend/app/schemas/billing.py backend/app/repositories/billing_repository.py backend/app/services/billing/billing_service.py backend/app/api/routes/billing.py backend/tests/test_billing_credit_packs.py
git commit -m "feat(billing): buy bamboo packs through the web gateway"
```

---

### Task 6: پنل ادمین

**Files:**
- Modify: `backend/app/admin/views.py` (چهار کلاس جدید بعد از `UsageCounterView`، برچسب‌های `COLUMN_LABELS`، و منوی `build_views`)
- Test: `backend/tests/test_billing_admin.py` (اضافه کردن تست‌ها)

**Interfaces:**
- Consumes (از Task 2): `CreditService(session).grant(user_id, delta, note)`
- Produces: slugهای پنل `credit-pack`، `feature-credit-price`، `credit-balance` و `credit-ledger-entry`. اگر starlette-admin slug دیگری بسازد، نام واقعی را در تست parametrize بگذارید.

- [ ] **Step 1: تست‌های شکست‌خورنده را بنویسید**

در `backend/tests/test_billing_admin.py`، import مدل‌ها را گسترش دهید:

```python
from backend.app.models.billing import (
    CreditBalance, CreditLedgerEntry, CreditPack, FeatureCreditPrice,
    Plan, Payment, Subscription, UsageCounter)
```

این تست‌ها را بعد از `test_a_non_free_plan_can_still_be_archived` اضافه کنید:

```python
def test_bamboo_packs_are_authored_but_never_deleted():
    view = _view_for(CreditPack)
    assert view.can_create(_request()) is True
    assert view.can_delete(_request()) is False


def test_a_pack_sku_must_start_with_bamboo_and_name_a_known_store():
    errors = _view_for(CreditPack).pack_errors
    assert errors({"credits": 50, "price_rials": 1000,
                   "gateway_skus": {"myket": "bamboo_50"}}) == {}
    assert "gateway_skus" in errors({"credits": 50, "price_rials": 1000,
                                     "gateway_skus": {"myket": "1month"}})
    assert "gateway_skus" in errors({"credits": 50, "price_rials": 1000,
                                     "gateway_skus": {"googleplay": "bamboo_50"}})
    assert "credits" in errors({"credits": 0, "price_rials": 1000, "gateway_skus": {}})
    assert "price_rials" in errors({"credits": 5, "price_rials": 0, "gateway_skus": {}})


def test_a_bamboo_price_needs_a_registered_feature_and_a_positive_amount():
    errors = _view_for(FeatureCreditPrice).price_errors
    assert errors({"feature_key": "tutor.message", "credits": 1}) == {}
    assert "feature_key" in errors({"feature_key": "tutor.mesage", "credits": 1})
    assert "credits" in errors({"feature_key": "tutor.message", "credits": 0})


def test_bamboo_balances_are_read_only_and_the_ledger_only_takes_grants():
    assert _view_for(CreditBalance).can_edit(_request()) is False
    ledger = _view_for(CreditLedgerEntry)
    assert ledger.can_create(_request()) is True
    assert ledger.can_edit(_request()) is False
    assert ledger.can_delete(_request()) is False


def test_support_grants_bamboo_but_cannot_price_it():
    from backend.app.admin.roles import Role

    assert _view_for(CreditLedgerEntry).can_create(_request(Role.SUPPORT)) is True
    assert _view_for(CreditPack).can_edit(_request(Role.SUPPORT)) is False
```

`parametrize` ِ `test_every_billing_list_page_renders` را گسترش دهید:

```python
@pytest.mark.parametrize("slug", ["plan", "subscription", "payment", "usage-counter",
                                  "credit-pack", "feature-credit-price",
                                  "credit-balance", "credit-ledger-entry"])
```

و بعد از `test_creating_a_subscription_through_the_panel_snapshots_the_plans_limits` اضافه کنید:

```python
def test_a_bamboo_grant_through_the_panel_lands_in_the_ledger_and_the_balance(panel):
    _login(panel)
    db = _TestSession()
    user_id = db.query(User).filter_by(phone=LEARNER_PHONE).first().id
    db.close()

    page = panel.get("/admin/credit-ledger-entry/create")
    assert page.status_code == 200
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    response = panel.post("/admin/credit-ledger-entry/create", data={
        "csrftoken": token, "user_id": user_id, "delta": "7", "note": "جبران خطا",
    }, follow_redirects=False)
    assert response.status_code in (200, 302, 303), response.text

    db = _TestSession()
    entry = db.query(CreditLedgerEntry).filter_by(user_id=user_id).one()
    assert (entry.kind, entry.delta, entry.note) == ("grant", 7, "جبران خطا")
    assert db.get(CreditBalance, user_id).balance == 7
    db.close()


def test_a_panel_grant_cannot_overdraw(panel):
    _login(panel)
    db = _TestSession()
    user_id = db.query(User).filter_by(phone=LEARNER_PHONE).first().id
    db.close()
    page = panel.get("/admin/credit-ledger-entry/create")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    panel.post("/admin/credit-ledger-entry/create", data={
        "csrftoken": token, "user_id": user_id, "delta": "-3", "note": "کسر",
    }, follow_redirects=False)
    db = _TestSession()
    assert db.query(CreditLedgerEntry).count() == 0
    db.close()
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_billing_admin.py -q -p no:cacheprovider`
Expected: FAIL با `AssertionError: no admin view registered for CreditPack`.

- [ ] **Step 3: viewها را اضافه کنید**

در `backend/app/admin/views.py`، بعد از `UsageCounterView`:

```python
def _positive_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


_PACK_STORES = ("myket", "bazaar")
_PACK_SKU_PREFIX = "bamboo_"


class CreditPackView(BaseView):
    """Bamboo packs: product configuration, like plans. Never deleted — a
    Payment keeps pointing at the pack it bought — only archived.

    A store SKU must start with `bamboo_`: the store gateways accept a fixed
    set of subscription products plus that prefix, so a pack named like a
    subscription (or Bazaar's `trial_subscription`) cannot slip through.
    """
    fields = ["id", "key", "title_fa", "credits", "price_rials", "gateway_skus",
              "is_archived", "sort_order", "created_at", "updated_at"]
    exclude_fields_from_create = ["id", "created_at", "updated_at"]
    exclude_fields_from_edit = ["id", "created_at", "updated_at"]
    searchable_fields = ["key", "title_fa"]
    sortable_fields = ["sort_order", "price_rials", "created_at"]
    fields_default_sort = [("sort_order", False)]

    @staticmethod
    def pack_errors(data: dict) -> dict:
        errors = {}
        if not _positive_int(data.get("credits")):
            errors["credits"] = "تعداد بامبو باید عدد صحیح مثبت باشد."
        if not _positive_int(data.get("price_rials")):
            errors["price_rials"] = "قیمت باید عدد صحیح مثبت باشد."
        skus = data.get("gateway_skus") or {}
        if isinstance(skus, str):
            import json
            try:
                skus = json.loads(skus or "{}")
            except ValueError:
                errors["gateway_skus"] = "SKUها JSON معتبر نیستند."
                return errors
        if not isinstance(skus, dict):
            errors["gateway_skus"] = "SKUها باید یک شیء JSON باشند."
            return errors
        for store, sku in skus.items():
            if store not in _PACK_STORES:
                errors["gateway_skus"] = (f"فروشگاه ناشناخته: {store}. "
                                          f"مجاز: {'، '.join(_PACK_STORES)}")
                break
            if not isinstance(sku, str) or not sku.startswith(_PACK_SKU_PREFIX):
                errors["gateway_skus"] = f"SKU «{sku}» باید با {_PACK_SKU_PREFIX} شروع شود."
                break
        return errors

    async def validate(self, request: Request, data: dict) -> None:
        errors = self.pack_errors(data)
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)

    def can_delete(self, request: Request) -> bool:
        return False


class FeatureCreditPriceView(BaseView):
    """What one use costs in bamboo. Deleting a row is the reversible way to
    stop selling a feature for bamboo. The key is checked against the closed
    registry, for the same reason `PlanView.validate_limits` checks it."""
    fields = ["feature_key", "credits"]
    exclude_fields_from_edit = ["feature_key"]

    @staticmethod
    def price_errors(data: dict) -> dict:
        from backend.app.services.billing.features import FEATURE_KEYS
        errors = {}
        if "feature_key" in data and data["feature_key"] not in FEATURE_KEYS:
            errors["feature_key"] = (f"کلید ناشناخته: {data['feature_key']}. "
                                     f"کلیدهای مجاز: {', '.join(sorted(FEATURE_KEYS))}")
        if not _positive_int(data.get("credits")):
            errors["credits"] = "قیمت بامبویی باید عدد صحیح مثبت باشد."
        return errors

    async def validate(self, request: Request, data: dict) -> None:
        errors = self.price_errors(data)
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)


class CreditBalanceView(ReadOnlyView):
    """For answering "my bamboo is wrong". Changed only through the ledger."""
    searchable_fields = ["user_id"]
    sortable_fields = ["balance", "updated_at"]
    fields_default_sort = [("updated_at", True)]


class CreditLedgerEntryView(BaseView):
    """The bamboo ledger: read-only history, plus one way in — a staff grant
    (positive) or correction (negative) with a reason. The create form never
    writes a row directly; it goes through `CreditService.grant`, so the
    balance moves in the same transaction and cannot be overdrawn."""
    fields = ["id", "user_id", "delta", "kind", "feature_key", "ref",
              "payment_id", "note", "created_at"]
    exclude_fields_from_create = ["id", "kind", "feature_key", "ref",
                                  "payment_id", "created_at"]
    searchable_fields = ["user_id", "ref", "payment_id"]
    sortable_fields = ["created_at"]
    fields_default_sort = [("created_at", True)]

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    async def create(self, request: Request, data: dict):
        from backend.app.services.billing.credit_service import CreditService
        session = request.state.session
        user_id = (data.get("user_id") or "").strip()
        delta = data.get("delta")
        note = (data.get("note") or "").strip()
        errors = {}
        if not user_id or session.get(auth.User, user_id) is None:
            errors["user_id"] = "کاربری با این شناسه پیدا نشد."
        if not isinstance(delta, int) or isinstance(delta, bool) or delta == 0:
            errors["delta"] = "مقدار باید عدد صحیح غیرصفر باشد."
        if not note:
            errors["note"] = "دلیل اعطا یا کسر را بنویسید."
        if errors:
            raise FormValidationError(errors)
        try:
            entry = CreditService(session).grant(user_id, delta, note)
        except ValueError as exc:
            raise FormValidationError({"delta": str(exc)}) from exc
        audit.record(request, "create", view_identity=self.key, tier=self.tier,
                     row_pk=entry.id, detail=f"bamboo:{delta}")
        return entry
```

> اگر starlette-admin مقدار `delta` را از فرم به‌صورت رشته تحویل داد (و تست بالا خطای `delta` گرفت)، قبل از چک بنویسید `delta = int(delta)` داخل `try/except (TypeError, ValueError)`. ورودی معتبر را به عدد تبدیل کنید، نه این‌که چک را حذف کنید.

در `COLUMN_LABELS`، فقط کلیدهایی را اضافه کنید که هنوز وجود ندارند (`kind` و `feature_key` الان هستند):

```python
    "credits": "بامبو",
    "balance": "موجودی بامبو",
    "delta": "تغییر",
    "ref": "شناسهٔ کار",
    "note": "دلیل",
    "credit_pack_id": "بستهٔ بامبو",
```

در `build_views()`، داخل `DropDown("اشتراک و پرداخت", ...)` بعد از `UsageCounterView(...)`:

```python
            # Bamboo pricing is the owner's call, like plans; balances and the
            # ledger are a learner's money, where support answers tickets.
            CreditPackView(billing.CreditPack, menu_label="بسته‌های بامبو",
                           display_name="بستهٔ بامبو", tier=Tier.OPERATIONAL),
            FeatureCreditPriceView(billing.FeatureCreditPrice, menu_label="قیمت بامبویی",
                                   display_name="قیمت بامبویی", tier=Tier.OPERATIONAL),
            CreditBalanceView(billing.CreditBalance, menu_label="موجودی بامبو",
                              display_name="موجودی بامبو", tier=Tier.BILLING),
            CreditLedgerEntryView(billing.CreditLedgerEntry, menu_label="دفتر بامبو",
                                  display_name="ردیف دفتر بامبو", tier=Tier.BILLING),
```

- [ ] **Step 4: اجرا کنید و ببینید که پاس می‌شود**

Run: `venv/bin/python -m pytest backend/tests/test_billing_admin.py backend/tests/test_admin_panel.py -q -p no:cacheprovider`
Expected: همه PASS. اگر `test_admin_panel.py` فهرست کامل viewها یا tierها را assert می‌کند، آن را با چهار view جدید به‌روز کنید. انتظار را تغییر دهید، نه رفتار را.

- [ ] **Step 5: Commit**

```bash
git add backend/app/admin/views.py backend/tests/test_billing_admin.py
git commit -m "feat(admin): bamboo packs, prices, balances and grants in the panel"
```

---

### Task 7: قرارداد API و mapperهای فرانت

**Files:**
- Modify: `front/curve/src/shared/api/billingApi.ts`
- Modify: `front/curve/src/shared/api/client.ts` (`ApiErrorDetails`)
- Modify: `front/curve/src/shared/api/billingMappers.ts`
- Test: `front/curve/scripts/api-mapping-check.ts`

**Interfaces:**
- Consumes (از Task 3 و 5): شکل پاسخ `/plans` و `/me` و `details` ِ ۴۰۲
- Produces:
  - تایپ‌ها: `CreditPack`، `BillingMe.credits`، `FeatureState.credit_price`
  - API: `billingApi.checkoutPack(packId, channel?)`
  - mapperها:
    - `formatBamboo(n)`
    - `bambooOfferLine(wall)`
    - `packsThatHelp(packs, wall)`
    - `paymentCallbackCopy(status, credits?)`
    - `featureUsageLine` برای حالت «قفل با قیمت»

- [ ] **Step 1: تست شکست‌خورنده را بنویسید**

در `front/curve/scripts/api-mapping-check.ts`، به import از `billingMappers.ts` این‌ها را اضافه کنید: `formatBamboo`، `bambooOfferLine` و `packsThatHelp`. بعد بعد از بلوک check‌های `paymentCallbackCopy` اضافه کنید:

```ts
// ---- bamboo (pay-as-you-go) --------------------------------------------------
check('bamboo amounts use Persian digits and the name «بامبو»', () => {
  assert.equal(formatBamboo(50), '۵۰ بامبو')
  assert.equal(formatBamboo(1200), '۱,۲۰۰ بامبو')
})

check('a wall bamboo can pass names its price and the balance; one it cannot is null', () => {
  assert.equal(
    bambooOfferLine({ credit_price: 3, credit_balance: 1 }),
    'این کار ۳ بامبو است؛ موجودی شما ۱ بامبو.',
  )
  assert.equal(bambooOfferLine({ credit_price: null, credit_balance: 4 }), null)
  // A subscriber's 402 carries no bamboo fields at all.
  assert.equal(bambooOfferLine({}), null)
})

check('only packs that would get the learner past the wall are offered', () => {
  const packs = [{ id: 'a', credits: 1 }, { id: 'b', credits: 10 }]
  assert.deepEqual(packsThatHelp(packs, { credit_price: 3, credit_balance: 1 }).map((p) => p.id), ['b'])
  assert.deepEqual(packsThatHelp(packs, { credit_price: 3, credit_balance: 2 }).map((p) => p.id), ['a', 'b'])
  assert.deepEqual(packsThatHelp(packs, { credit_price: null }), [])
  assert.deepEqual(packsThatHelp(packs, {}), [])
})

check('a paid bamboo order says how much bamboo arrived', () => {
  const copy = paymentCallbackCopy('paid', 50)
  assert.equal(copy.tone, 'success')
  assert.equal(copy.body, '۵۰ بامبو به حساب شما اضافه شد.')
  assert.notEqual(paymentCallbackCopy('paid').body, copy.body)
})

check('a feature locked on the plan but sold for bamboo says so', () => {
  assert.equal(
    featureUsageLine({ locked: true, label_fa: 'یادگیری تطبیقی', credit_price: 3 }),
    'یادگیری تطبیقی: با ۳ بامبو',
  )
  assert.equal(
    featureUsageLine({ locked: true, label_fa: 'یادگیری تطبیقی', credit_price: null }),
    'یادگیری تطبیقی: در پلن شما نیست',
  )
})
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `cd front/curve && npm run -s test:api`
Expected: FAIL با `SyntaxError: The requested module ... does not provide an export named 'formatBamboo'`.

- [ ] **Step 3: تایپ‌ها و API**

`front/curve/src/shared/api/billingApi.ts`:

```ts
/** A bamboo pack (pay-as-you-go credits). Sold on the web only in phase 1:
 *  the backend sends none to a store channel. */
export interface CreditPack {
  id: string
  key: string
  title_fa: string
  credits: number
  price_rials: number
}
```

به `FeatureState` اضافه کنید:

```ts
  /** Bamboo per use; `null` when not sold for bamboo, and always `null` for
   *  a subscriber (bamboo is never spent while subscribed). */
  credit_price?: number | null
```

`BillingMe`:

```ts
export interface BillingMe {
  plan: { key: string | null; title_fa: string; ends_at: string | null }
  features: Record<string, FeatureState>
  credits: { balance: number }
}
```

در `getPlans`، تایپ پاسخ را `{ plans: Plan[]; credit_packs: CreditPack[]; gateways: string[] }` کنید و بعد از `checkout` اضافه کنید:

```ts
  /** Start a bamboo purchase. Web gateway only in phase 1. */
  checkoutPack: (packId: string, channel: string = billingChannel()) =>
    apiFetch<{ payment_id: string; redirect_url: string }>(
      '/api/app/billing/checkout',
      {
        method: 'POST',
        headers: { Authorization: `Bearer ${getToken() ?? ''}` },
        body: JSON.stringify({ credit_pack_id: packId, channel }),
      },
    ),
```

در `front/curve/src/shared/api/client.ts`، به `ApiErrorDetails` اضافه کنید:

```ts
  /** Bamboo per use of this feature, `null` when it can't be bought with
   *  bamboo. Present only for a learner without a subscription. */
  credit_price?: number | null
  credit_balance?: number
```

- [ ] **Step 4: mapperها**

در `front/curve/src/shared/api/billingMappers.ts`:

```ts
/** `50` -> «۵۰ بامبو». Bamboo is the learner-facing name for credits. */
export function formatBamboo(amount: number): string {
  return `${toFa(amount.toLocaleString('en-US'))} بامبو`
}

/** The upgrade sheet's bamboo line, or `null` when bamboo can't pass this
 *  wall (no price, or a subscriber's 402, which carries no bamboo fields). */
export function bambooOfferLine(wall: { credit_price?: number | null; credit_balance?: number }): string | null {
  if (typeof wall.credit_price !== 'number') return null
  return `این کار ${formatBamboo(wall.credit_price)} است؛ موجودی شما ${formatBamboo(wall.credit_balance ?? 0)}.`
}

/** Packs that would actually get the learner past this wall: the feature is
 *  sold for bamboo and the pack plus the current balance covers one use. */
export function packsThatHelp<P extends { credits: number }>(
  packs: P[],
  wall: { credit_price?: number | null; credit_balance?: number },
): P[] {
  const price = wall.credit_price
  if (typeof price !== 'number') return []
  const balance = wall.credit_balance ?? 0
  return packs.filter((p) => balance + p.credits >= price)
}
```

در `featureUsageLine`، خط `if (feature.locked) ...` را عوض کنید:

```ts
  if (feature.locked) {
    return typeof feature.credit_price === 'number'
      ? `${feature.label_fa}: با ${formatBamboo(feature.credit_price)}`
      : `${feature.label_fa}: در پلن شما نیست`
  }
```

`paymentCallbackCopy` یک پارامتر دوم می‌گیرد. در شاخهٔ `paid`، متن را بر اساس آن انتخاب کنید و یک خط به doc comment اضافه کنید: «`credits`: a bamboo order's size, from the callback's `?credits=`.»

```ts
export function paymentCallbackCopy(
  status: string | null,
  credits?: number | null,
): { tone: PaymentCallbackTone; title: string; body: string } {
  if (status === 'paid') {
    return {
      tone: 'success',
      title: 'پرداخت با موفقیت انجام شد',
      body: credits
        ? `${formatBamboo(credits)} به حساب شما اضافه شد.`
        : 'پلن شما فعال شد. می‌توانید از امکانات جدید استفاده کنید.',
    }
  }
  // (failed / pending branches unchanged)
```

- [ ] **Step 5: اجرا کنید و ببینید که پاس می‌شود**

Run: `cd front/curve && npm run -s test:api && npx tsc -b`
Expected: `api-mapping check passed (57 assertions)` (۵۲ چک قبلی + ۵ چک جدید) و `TypeScript: No errors found`. اگر `tsc` جایی را که `BillingMe` ساخته می‌شود (fixtureها) به خاطر نبودن `credits` رد کرد، `credits: { balance: 0 }` را به آن اضافه کنید.

- [ ] **Step 6: Commit**

```bash
git add front/curve/src/shared/api/billingApi.ts front/curve/src/shared/api/client.ts front/curve/src/shared/api/billingMappers.ts front/curve/scripts/api-mapping-check.ts
git commit -m "feat(web): bamboo contract and mappers"
```

---

### Task 8: UI بامبو (Paywall، صفحهٔ پلن‌ها، شیت ارتقا، صفحهٔ نتیجه)

**Files:**
- Create: `front/curve/src/assets/bamboo.svg`
- Modify: `front/curve/src/shared/hooks/usePlanPurchase.ts`
- Modify: `front/curve/src/shared/components/Paywall.tsx`
- Modify: `front/curve/src/pages/Plans/PlansPage.tsx`
- Modify: `front/curve/src/app/components/UpgradeSheet.tsx`
- Modify: `front/curve/src/pages/Plans/CallbackPage.tsx`

**Interfaces:**
- Consumes (از Task 7): `CreditPack`، `billingApi.checkoutPack`، `formatBamboo`، `bambooOfferLine`، `packsThatHelp`، `paymentCallbackCopy(status, credits)`
- Produces:
  - `Paywall` دو prop جدید و اختیاری می‌گیرد: `packs?: CreditPack[]` و `balance?: number`
  - `PlanPurchase.buyPack(pack: CreditPack): Promise<void>`

- [ ] **Step 1: آیکون**

`front/curve/src/assets/bamboo.svg`:

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
  <rect x="9" y="2" width="6" height="20" rx="3" fill="#5BAE4A"/>
  <path d="M9 8h6M9 14h6" stroke="#2F7A2A" stroke-width="1.6" stroke-linecap="round"/>
  <path d="M15 7c2.5-2 5-2 6-1.5-1 2.5-3.5 3.5-6 3z" fill="#7CC765"/>
  <path d="M9 13c-2.5-2-5-2-6-1.5 1 2.5 3.5 3.5 6 3z" fill="#7CC765"/>
</svg>
```

- [ ] **Step 2: `usePlanPurchase.buyPack`**

در `front/curve/src/shared/hooks/usePlanPurchase.ts`، `CreditPack` را از `billingApi` import کنید و به `PlanPurchase` اضافه کنید:

```ts
  /** Buy a bamboo pack: web gateway only in phase 1 (no pack reaches a store
   *  channel), so this is always a redirect. */
  buyPack: (pack: CreditPack) => Promise<void>
```

داخل hook، بعد از `buy`:

```ts
  const buyPack = useCallback(
    async (pack: CreditPack) => {
      if (buyingId) return
      setBuyingId(pack.id)
      try {
        const { redirect_url } = await billingApi.checkoutPack(pack.id, channel)
        window.location.href = redirect_url
      } catch (e) {
        toast.show(errorMessage(e, 'شروع خرید ناموفق بود.'))
        setBuyingId(null)
      }
    },
    [buyingId, channel, toast],
  )
```

و `return { buyingId, pending, buy, buyPack, reset }`.

- [ ] **Step 3: `Paywall`**

در `front/curve/src/shared/components/Paywall.tsx`:

۱) importها:

```ts
import type { BillingMe, CreditPack, Plan } from '../api/billingApi'
import bambooIcon from '../../assets/bamboo.svg'
```

و `formatBamboo` را به import از `../api/billingMappers` اضافه کنید.

۲) به `PaywallProps`:

```ts
  /** Bamboo packs on offer, under the plans. Empty or absent: none shown. */
  packs?: CreditPack[]
  /** The learner's bamboo balance, shown above the packs. */
  balance?: number
```

۳) بالای بدنهٔ کامپوننت:

```tsx
export function Paywall({
  plans, packs = [], balance, labels, channel, canPay, highlight, header, onCredited, onLegal,
}: PaywallProps) {
  const [selectedId, setSelectedId] = useState(plans[0]?.id ?? packs[0]?.id)
  const purchase = usePlanPurchase(channel, onCredited)
  const selected = plans.find((p) => p.id === selectedId) ?? (packs.length ? undefined : plans[0])
  const selectedPack = packs.find((k) => k.id === selectedId)
  const store = isStoreChannel(channel)
  const paymentCopy = storePaymentCopy(channel)

  function select(id: string) {
    if (purchase.buyingId) return
    setSelectedId(id)
    if (purchase.pending && purchase.pending.planId !== id) purchase.reset()
  }
```

> رفتار قبلی حفظ می‌شود: وقتی بسته‌ای نیست، `selected` همچنان به `plans[0]` برمی‌گردد. وقتی بسته هست، انتخاب نشدن هیچ پلنی یعنی بسته انتخاب شده است.

۴) `onSelect={() => select(plan)}` در `PlanOption` می‌شود `onSelect={() => select(plan.id)}`. کل radiogroup پلن‌ها را داخل `{plans.length > 0 && ( ... )}` بگذارید.

۵) بعد از radiogroup پلن‌ها، داخل همان Box اسکرول:

```tsx
        {packs.length > 0 && (
          <Box sx={{ pt: plans.length ? '18px' : '6px' }}>
            <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', mb: '10px' }}>
              <Typography component="h3" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>
                خرید بامبو
              </Typography>
              {balance != null && (
                <Typography sx={{ fontSize: 12, color: tokens.muted }}>موجودی شما: {formatBamboo(balance)}</Typography>
              )}
            </Box>
            <Box role="radiogroup" aria-label="انتخاب بستهٔ بامبو" sx={{ display: 'grid', gap: '12px', pb: '4px' }}>
              {packs.map((pack) => (
                <PackOption
                  key={pack.id}
                  pack={pack}
                  selected={pack.id === selectedPack?.id}
                  onSelect={() => select(pack.id)}
                />
              ))}
            </Box>
          </Box>
        )}
```

۶) دکمهٔ اصلی. در شاخهٔ آخر (`<PrimaryButton disabled=... onClick=...>`):

```tsx
          <PrimaryButton
            disabled={busy || (!selected && !selectedPack)}
            onClick={() => {
              if (selectedPack) void purchase.buyPack(selectedPack)
              else if (selected) void purchase.buy(selected)
            }}
          >
            {busy ? (store ? 'در حال آماده‌سازی خرید…' : 'در حال انتقال به درگاه…') : 'ادامه'}
          </PrimaryButton>
```

و `features` را فقط برای پلن حساب کنید (این خط بدون تغییر درست است، چون `selected` برای بسته `undefined` است).

۷) کامپوننت جدید در انتهای فایل:

```tsx
function PackOption({
  pack, selected, onSelect,
}: { pack: CreditPack; selected: boolean; onSelect: () => void }) {
  return (
    <Box
      component="button"
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      sx={{
        display: 'flex', alignItems: 'center', gap: '12px',
        width: '100%', minHeight: 64, p: '14px 14px', textAlign: 'start',
        fontFamily: 'inherit', cursor: 'pointer',
        borderRadius: '18px',
        border: `2px solid ${selected ? tokens.accent : tokens.border}`,
        bgcolor: selected ? tokens.accentPale : tokens.surface,
        color: tokens.fg,
        transition: 'border-color 120ms, background-color 120ms',
        '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: '2px' },
      }}
    >
      <Box component="img" src={bambooIcon} alt="" sx={{ width: 28, height: 28, flexShrink: 0 }} />
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography sx={{ fontSize: 14.5, fontWeight: 800, color: tokens.fg }}>{pack.title_fa}</Typography>
        <Typography sx={{ fontSize: 12, color: tokens.muted }}>{formatBamboo(pack.credits)}</Typography>
      </Box>
      <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg, flexShrink: 0 }}>
        {formatRials(pack.price_rials)}
      </Typography>
    </Box>
  )
}
```

- [ ] **Step 4: `PlansPage`**

در `front/curve/src/pages/Plans/PlansPage.tsx`:
- داخل `useAsync`، `return { ...plans, labels, balance: me.credits.balance }`.
- شرط خالی بودن: `res.data.plans.length === 0 && res.data.credit_packs.length === 0`.
- دو prop به `<Paywall>`: `packs={res.data.credit_packs}` و `balance={res.data.balance}`.

- [ ] **Step 5: `UpgradeSheet`**

در `front/curve/src/app/components/UpgradeSheet.tsx`:
- import: `CreditPack` از `billingApi`، و `bambooOfferLine` و `packsThatHelp` از `billingMappers`.
- به `Offer` اضافه کنید: `packs: CreditPack[]` و `balance: number`.
- در `.then`:

```ts
          const plans = plansThatHelp(res.plans, wall ?? {})
          // Bamboo only when this wall can be passed with it (the backend sends
          // the price only to a learner without a subscription).
          const packs = packsThatHelp(res.credit_packs, wall ?? {})
          setOffer({ channel, plans, packs, balance: me.credits.balance,
                     canPay: res.gateways.length > 0, labels })
```

- `sellable`:

```ts
  const sellable = offer && offer.canPay && (offer.plans.length > 0 || offer.packs.length > 0) ? offer : null
  const bamboo = detail && bambooOfferLine(detail)
```

- در `heading`، بعد از بلوک `resets`:

```tsx
      {bamboo && (
        <Typography sx={{ mt: '6px', color: tokens.fg, fontSize: 12.5, fontWeight: 700 }}>
          {bamboo}
        </Typography>
      )}
```

- به `<Paywall>` اضافه کنید: `packs={sellable.packs}` و `balance={sellable.balance}`.

- [ ] **Step 6: `CallbackPage`**

```ts
  const credits = Number(params.get('credits')) || null
  const copy = paymentCallbackCopy(params.get('status'), credits)
```

- [ ] **Step 7: چک‌ها**

Run: `cd front/curve && npm run -s test:api && npx tsc -b && npm run -s lint && npm run -s test:rtl`
Expected: هر چهار پاس می‌شوند. lint نباید warning جدیدی داشته باشد؛ دو warning فعلی `only-export-components` را نادیده بگیرید.

- [ ] **Step 8: دود دستی در مرورگر** (با skill `run` یا `npm run dev` و بک‌اند محلی با `PAYMENT_GATEWAY=mock`)

1. با پنل یا shell یک `CreditPack` و یک `FeatureCreditPrice(tutor.message, 1)` بسازید. `tutor.message` در پلن رایگان باشد با `daily: 1`.
2. `/app/plans` را باز کنید. بخش «خرید بامبو» با موجودی ۰ دیده می‌شود. یک بسته بخرید (mock pay → ok). صفحهٔ نتیجه باید بنویسد «… بامبو به حساب شما اضافه شد.»
3. دو پیام به پاندرابات بفرستید. پیام اول از سهمیه و پیام دوم با بامبو پرداخت می‌شود، پس موجودی یکی کم می‌شود.
4. موجودی را با پنل صفر کنید و پیام بفرستید. شیت ارتقا باز می‌شود، خط «این کار ۱ بامبو است؛ موجودی شما ۰ بامبو.» را نشان می‌دهد و بسته‌ها زیر پلن‌ها هستند.
5. در عرض موبایل (۳۷۵px)، شیت بدون اسکرول افقی و در تم تیره خوانا باشد.

- [ ] **Step 9: Commit**

```bash
git add front/curve/src/assets/bamboo.svg front/curve/src/shared/hooks/usePlanPurchase.ts front/curve/src/shared/components/Paywall.tsx front/curve/src/pages/Plans/PlansPage.tsx front/curve/src/app/components/UpgradeSheet.tsx front/curve/src/pages/Plans/CallbackPage.tsx
git commit -m "feat(web): sell bamboo packs in the paywall, plans page and upgrade sheet"
```

---

### Task 9: تأیید نهایی

- [ ] **Step 1: کل تست‌های بک‌اند**

Run: `venv/bin/python -m pytest backend/tests -q -p no:cacheprovider 2>&1 | grep '^FAILED' | sed 's/ - .*//' | sort > /tmp/after.txt; diff <(sort docs/superpowers/plans/2026-10-07-pay-as-you-go-phase1.baseline.txt) /tmp/after.txt`
Expected: `diff` خالی است، یعنی هیچ شکست جدیدی اضافه نشده. (فایل baseline را در Step 2 همین task می‌سازید، از پیوست الف.)

- [ ] **Step 2: فایل baseline را بسازید و commit کنید**

محتوای پیوست الف را (هر خط با پیشوند `FAILED `) در `docs/superpowers/plans/2026-10-07-pay-as-you-go-phase1.baseline.txt` بنویسید، Step 1 را اجرا کنید، و commit کنید:

```bash
git add -f docs/superpowers/plans/2026-10-07-pay-as-you-go-phase1.baseline.txt
git commit -m "test: pay-as-you-go phase 1 baseline failures from develop"
```

- [ ] **Step 3: فرانت**

Run: `cd front/curve && npm run -s test:api && npx tsc -b && npm run -s lint && npm run -s build`
Expected: همه پاس.

- [ ] **Step 4: پوشش spec**

برای هر بخش spec (۱ تا ۷) بررسی کنید که task مربوط به آن انجام شده است. بخش‌های فاز ۲ و ۳ (مایکت، بازار، و تشخیص «اعمال شد» برای فروشگاه) عمداً خارج از این برنامه‌اند.

---

## پیوست الف — شکست‌های از قبل موجود روی `develop` (32cf69d)

این ۳۲ تست قبل از هر تغییری شکست می‌خورند. به نظر می‌رسد به محیط محلی (`.env` و ایندکس کتاب‌ها) وابسته‌اند. هیچ task ای نباید آن‌ها را درست کند یا به این فهرست چیزی اضافه کند.

```
backend/tests/test_adaptive_security.py::test_other_user_cannot_hydrate_generate_or_read_lesson
backend/tests/test_adaptive_security.py::test_owner_can_still_hydrate_own_node
backend/tests/test_adaptive_security.py::test_unauthenticated_caller_is_rejected
backend/tests/test_billing_route_coverage.py::test_no_admin_routes_exist_unclassified
backend/tests/test_intent_router.py::test_service_picks_direct_branch_for_followup
backend/tests/test_intent_router.py::test_service_schedules_build_and_skips_accept_step
backend/tests/test_intent_router.py::test_unknown_intent_falls_back
backend/tests/test_multibook.py::test_debug_book_index_endpoint
backend/tests/test_multibook.py::test_get_books_meta_returns_all_books
backend/tests/test_multibook.py::test_planner_index_has_no_fake_books_or_grades
backend/tests/test_multibook.py::test_query_normalizer_feeds_glossary_terms
backend/tests/test_roadmap_auth.py::test_authenticated_create_is_owned_and_listed
backend/tests/test_roadmap_auth.py::test_detail_ownership_enforced
backend/tests/test_roadmap_auth.py::test_list_scoped_per_user
backend/tests/test_roadmap_auth.py::test_unauthenticated_flow_still_works
backend/tests/test_roadmap_coverage.py::test_benzene_discovery_is_cross_book_and_official_only
backend/tests/test_subject_router.py::test_concept_for_unavailable_subject_unsupported
backend/tests/test_subject_router.py::test_math_concept_now_available
backend/tests/test_subject_router.py::test_math_subject_plus_grade_routes_to_math_collection
backend/tests/test_subject_router.py::test_unavailable_subject_is_unsupported
backend/tests/test_tutor.py::test_message_stream_emits_tokens_and_done
backend/tests/test_tutor.py::test_post_message_includes_roadmap_suggestion
backend/tests/test_tutor.py::test_subjects_reports_availability
backend/tests/test_tutor.py::test_unavailable_subject_rejected
backend/tests/test_tutor_rag.py::test_answer_depth_changes_the_shape_not_just_the_prompt_text
backend/tests/test_tutor_rag.py::test_false_claim_reaches_the_answer_prompt_only_when_labelled
backend/tests/test_tutor_rag.py::test_quiz_reply_builds_a_question_from_the_previous_answers_sources
backend/tests/test_tutor_roadmap_suggestion.py::test_accept_after_created_is_conflict
backend/tests/test_tutor_roadmap_suggestion.py::test_accept_triggers_build_and_marks_created
backend/tests/test_tutor_roadmap_suggestion.py::test_cross_user_returns_404
backend/tests/test_tutor_roadmap_suggestion.py::test_decline_marks_terminal
backend/tests/test_tutor_roadmap_suggestion.py::test_suggestion_persisted_on_send_and_returned_in_list
```
