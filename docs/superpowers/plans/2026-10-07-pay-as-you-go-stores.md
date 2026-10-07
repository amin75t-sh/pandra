# برنامهٔ پیاده‌سازی بامبو — فاز ۲ و ۳ (مایکت و بازار)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**هدف:** بسته‌های بامبو در اپ اندروید هم فروخته شوند، هم از مایکت و هم از بازار. چالش روزانه هیچ‌وقت با بامبو فروخته نمی‌شود و فقط در پلن‌ها می‌ماند (قانون محصول).

**معماری:**
- **محصول consumable با پیشوند تشخیص داده می‌شود.** SKUای که با `bamboo_` شروع شود یک محصول consumable (بستهٔ بامبو) است. این قانون در backend (`gateways.is_bamboo_sku`) و در اپ (`StoreCatalog.isConsumable`) یکسان پیاده می‌شود. لینک خرید پارامتر `type` نمی‌گیرد.
- **backend:** checkout و verify ِ فروشگاهی برای بسته‌ها باز می‌شود. خرید بسته از همان مسیر `settle` → `grant_purchase` می‌گذرد. idempotency همان `purchase_token_hash` است.
- **بازار:** خرید consumable را با endpoint ِ `validate/<package>/inapp/<sku>/purchases/<token>/` و همان header پیشخان تأیید می‌کند.
- **اپ:** هر دو flavor روی یک برنچ ساخته می‌شوند. بازار برای بسته‌ها `purchaseProduct` و پس از تأیید سرور `consumeProduct` را صدا می‌زند. مایکت همین الان همه‌چیز را consume می‌کند و فقط باید SKU را بپذیرد.

**تکنولوژی:**
- backend: FastAPI، SQLAlchemy 2.0، pytest
- فرانت: React/TS، چک‌ها با `node scripts/api-mapping-check.ts`
- اپ: Kotlin، Poolakey 2.2.0 (بازار)، Myket IabHelper، تست‌های JUnit

**Spec:** `docs/superpowers/specs/2026-10-07-pay-as-you-go-design.md` (بخش ۳، «مایکت» و «بازار»). فاز ۱ در `develop` @ 52bbc54 است.

## محیط کار

| ریپو | مسیر | برنچ | پایه |
|---|---|---|---|
| web-pwa | `/Users/amin/programing/projact/ta-highschool/web-pwa` | `feat/bamboo-stores` | `develop` @ 52bbc54 |
| اپ | `/private/tmp/claude-501/-Users-amin-programing-projact-ta-highschool/0626288a-ddbc-4c9d-b143-f3d501375036/scratchpad/app-bamboo` (worktree) | `feat/bamboo-stores` | `codex/myket-release` @ adc39e2 (شامل کل `main`) |

**دستورها:**
- **تست backend:** `venv/bin/python -m pytest <path> -q -p no:cacheprovider`
- **مبنای backend:** `docs/superpowers/plans/2026-10-07-pay-as-you-go-phase1.baseline.txt` (۳۲ شکست از قبل). معیار: شکست جدیدی اضافه نشود.
- **فرانت** (در `front/curve`): `npm run -s test:api && npx tsc -b && npm run -s lint`. مبنا: ۵۸ assertion.
- **اپ** (در `<worktree>/android`): `./gradlew :app:testBazaarDebugUnitTest :app:testMyketDebugUnitTest -q`. الان پاس است.
  - `pub get` در این شبکه شکست می‌خورد. `.dart_tool` و `gradlew` از checkout ِ اصلی کپی شده‌اند و در `.gitignore` هستند، پس نباید commit شوند.
- **commit:** فقط با `git add <paths>` صریح. پیام با `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` تمام شود. هیچ push ای انجام نشود.

## Global Constraints

- SKU ِ هر بستهٔ بامبو با `bamboo_` شروع می‌شود و بعد از پیشوند دست‌کم یک نویسه دارد. SKUهای اشتراک (`1month`، `3month`، `1year`) دست نمی‌خورند. `trial_subscription` ِ بازار همچنان رد می‌شود.
- **چالش روزانه فقط در پلن:** `daily_challenge` هیچ‌وقت قیمت بامبویی نمی‌گیرد. این یک قانون محصول است، نه یک کار نیمه‌تمام.
- **ایمنی تأیید خرید:**
  - یک purchase token فقط یک بار بامبو می‌دهد.
  - تأیید دوبارهٔ همان خرید (اپ پس از crash دوباره می‌فرستد) ۲xx می‌گیرد و چیزی اضافه نمی‌کند.
  - توکنِ کاربر دیگر ۴۰۹ می‌گیرد.
  - تأییدِ سرور همیشه **قبل** از consume ِ اپ انجام می‌شود.
- **پاسخ تأیید بازار برای consumable:**
  - `kind` باید `androidpublisher#inappPurchase` باشد.
  - `purchaseState == 0` یعنی پرداخت‌شده؛ `1` یعنی refund، که رد می‌شود.
  - `consumptionState` تصمیمی نمی‌گیرد و فقط در `raw` نگه داشته می‌شود. دلیل: مستندات بازار معنای ۰ و ۱ آن را برعکس ِ Google تعریف کرده و تأیید ما قبل از consume است.
  - فقط `404` + `error == "not_found"` یعنی «چنین خریدی نیست». هر خطای دیگر `pending` است.
- **کانال‌ها:** یک بسته روی کانال فروشگاه فقط وقتی فروخته و نمایش داده می‌شود که برای همان فروشگاه SKU داشته باشد.
- تست‌هایی که از قبل شکست می‌خورند (پیوست الف ِ برنامهٔ فاز ۱) نه درست می‌شوند و نه به آن‌ها اضافه می‌شود.

## Review Focus

1. **تأیید دوبارهٔ همان توکن برای همان سفارش، بعد از پرداخت.** مسیر بازگرداندن خرید در اپ دقیقاً همین را می‌فرستد. باید ۲xx بگیرد و بامبو اضافه نشود. تست در Task 2.
2. **همان توکن با یک سفارش دیگرِ همان کاربر** (کاربر دو بار «خرید» زده). باید ۲xx بگیرد و بامبو اضافه نشود. تست در Task 2.
3. **بسته‌ای که برای یک فروشگاه SKU ندارد.** روی آن کانال نمایش داده نمی‌شود و checkout آن ۴۰۰ می‌دهد. تست در Task 2.
4. **refund در بازار** (`purchaseState: 1`). بامبویی داده نمی‌شود. تست در Task 1.
5. **خرید بسته در اپ و برگشت به صفحه.** فرانت باید «بامبو اضافه شد» را از روی بیشتر شدن موجودی تشخیص دهد، نه از روی عوض شدن پلن. تست در Task 3.

---

### Task 1: پذیرش SKU ِ بامبو در gatewayها، و تأیید خرید consumable ِ بازار

**Files:**
- Modify: `backend/app/services/billing/gateways.py`
- Modify: `backend/app/services/billing/features.py` (فقط comment؛ قانون چالش روزانه)
- Test: `backend/tests/test_billing_bazaar.py` (اضافه کردن تست‌ها)، `backend/tests/test_billing_myket.py` (یک تست)

**Interfaces:**
- Produces:
  - `gateways.BAMBOO_SKU_PREFIX = "bamboo_"`
  - `gateways.is_bamboo_sku(sku: str) -> bool`
  - `BazaarGateway.verify_receipt` برای SKU ِ بامبو، `_verify_inapp` را صدا می‌زند و برای خرید پرداخت‌شده `Verdict(status="paid", gateway_ref="")` برمی‌گرداند.
  - `MyketGateway.verify_receipt` SKU ِ بامبو را می‌پذیرد.

- [ ] **Step 1: تست‌های شکست‌خورنده**

به انتهای بخش «the adapter» در `backend/tests/test_billing_bazaar.py` اضافه کنید:

```python
INAPP = "androidpublisher#inappPurchase"


def test_a_bamboo_sku_is_checked_on_the_inapp_purchase_endpoint():
    gw, seen = _gateway(404, {"error": "not_found"})
    gw.verify_receipt(Payment(id="p"), "tok/1", "bamboo_50")
    assert seen["url"] == ("https://pardakht.cafebazaar.ir/devapi/v2/api/validate/"
                           "ir.pandra.bot/inapp/bamboo_50/purchases/tok%2F1/")
    assert seen["headers"] == {"CAFEBAZAAR-PISHKHAN-API-SECRET": "secret"}


def test_a_paid_bamboo_purchase_is_paid_whatever_its_consumption_state():
    for consumed in (0, 1):
        gw, _ = _gateway(200, {"kind": INAPP, "purchaseState": 0,
                               "consumptionState": consumed,
                               "developerPayload": "p", "purchaseTime": 1414181378566})
        verdict = gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50")
        assert verdict.status == "paid"
        assert verdict.gateway_ref == ""
        assert verdict.raw["consumptionState"] == consumed


def test_a_refunded_bamboo_purchase_is_refused():
    gw, _ = _gateway(200, {"kind": INAPP, "purchaseState": 1, "consumptionState": 1})
    verdict = gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50")
    assert (verdict.status, verdict.reason) == ("failed", "purchase_state_1")


def test_a_bamboo_answer_of_the_wrong_kind_is_refused():
    gw, _ = _gateway(200, {"kind": KIND, "purchaseState": 0})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").reason == "unexpected_kind"


def test_an_unknown_bamboo_purchase_is_refused_and_other_errors_stay_pending():
    gw, _ = _gateway(404, {"error": "not_found"})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").status == "failed"
    gw, _ = _gateway(404, {"error": "invalid_value"})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").status == "pending"
    gw, _ = _gateway(500, {})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").status == "pending"
    gw, _ = _gateway(0, URLError("down"))
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").status == "pending"
    gw, _ = _gateway(200, {"kind": INAPP, "purchaseState": "x"})
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").status == "pending"


def test_the_bare_prefix_is_not_a_bamboo_sku():
    from backend.app.services.billing.gateways import is_bamboo_sku
    assert is_bamboo_sku("bamboo_50")
    assert not is_bamboo_sku("bamboo_")
    assert not is_bamboo_sku("1month")
    assert not is_bamboo_sku("trial_subscription")
```

(اگر `URLError` در import های بالای فایل نیست، `from urllib.error import URLError` را اضافه کنید.)

به `backend/tests/test_billing_myket.py`:

```python
def test_the_myket_adapter_accepts_a_bamboo_product():
    seen = {}

    def http_post(url, headers, payload, timeout):
        seen["url"] = url
        return 200, {"purchaseState": 0}
    gw = MyketGateway("ir.pandra.bot", "access-secret", http_post=http_post)
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_50").status == "paid"
    assert seen["url"].endswith("/purchases/products/bamboo_50/verify")
    assert gw.verify_receipt(Payment(id="p"), "tok", "bamboo_").reason == "unsupported_product"
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_billing_bazaar.py backend/tests/test_billing_myket.py -q -p no:cacheprovider`
Expected: تست‌های جدید FAIL. مثلاً `ImportError: cannot import name 'is_bamboo_sku'`، یا `unsupported_product` برای `bamboo_50`.

- [ ] **Step 3: پیاده‌سازی**

در `gateways.py`، بعد از `MYKET_PRODUCT_IDS`:

```python
_INAPP_KIND = "androidpublisher#inappPurchase"

# A bamboo pack's store product. Packs are consumable one-off products, so
# they can never collide with the subscription SKUs above, and the prefix is
# the whole rule for telling one from the other — the Android app holds the
# same rule in StoreCatalog.isConsumable.
BAMBOO_SKU_PREFIX = "bamboo_"


def is_bamboo_sku(sku: str) -> bool:
    return (isinstance(sku, str) and sku.startswith(BAMBOO_SKU_PREFIX)
            and len(sku) > len(BAMBOO_SKU_PREFIX))
```

در `BazaarGateway.verify_receipt`، اول متد:

```python
        if is_bamboo_sku(product_id):
            return self._verify_inapp(payment, purchase_token, product_id)
```

و متد جدید در `BazaarGateway`:

```python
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
```

در `MyketGateway.verify_receipt`، شرط اول را عوض کنید:

```python
        if product_id not in MYKET_PRODUCT_IDS and not is_bamboo_sku(product_id):
            return Verdict(status="failed", reason="unsupported_product")
```

در docstring کلاس `BazaarGateway`، بعد از خط اول اضافه کنید: `Bamboo packs (SKU prefix bamboo_) are consumables and go to _verify_inapp.`

در `features.py`، کامنت بالای `CREDIT_CHARGEABLE_KEYS` را با این عوض کنید:

```python
# Features that may carry a bamboo price. The daily challenge is a product
# rule, not a gap: it belongs to the plans and is never sold for bamboo
# (its route is also check-only, so a price would never be charged).
```

- [ ] **Step 4: اجرا کنید و ببینید که پاس می‌شود**

Run: `venv/bin/python -m pytest backend/tests/test_billing_bazaar.py backend/tests/test_billing_myket.py backend/tests/test_paywall_credits.py -q -p no:cacheprovider`
Expected: همه PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/billing/gateways.py backend/app/services/billing/features.py backend/tests/test_billing_bazaar.py backend/tests/test_billing_myket.py
git commit -m "feat(billing): store gateways accept bamboo packs; Bazaar in-app verification"
```

---

### Task 2: checkout و verify ِ فروشگاهی برای بسته‌ها

**Files:**
- Modify: `backend/app/repositories/billing_repository.py` (`open_store_payment`)
- Modify: `backend/app/services/billing/billing_service.py` (`_store_checkout`، `checkout`، `checkout_pack`، `verify_store_purchase`، `_already_credited`)
- Modify: `backend/app/api/routes/billing.py` (`list_plans`)
- Test: `backend/tests/test_billing_store_packs.py` (جدید)

**Interfaces:**
- Consumes (از Task 1): `gateways.is_bamboo_sku`
- Produces:
  - `POST /checkout {credit_pack_id, channel: "myket"|"bazaar"}` → `redirect_url = pandra://purchase?sku=<bamboo_…>&order=<payment id>`
  - `POST /myket/verify` و `/bazaar/verify` برای سفارش بسته: بامبو را اعطا می‌کنند و idempotent هستند.
  - `GET /plans?channel=<store>` بسته‌هایی را برمی‌گرداند که برای همان فروشگاه SKU دارند.

- [ ] **Step 1: تست شکست‌خورنده**

`backend/tests/test_billing_store_packs.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo packs bought inside the Android app (Myket and Bazaar), verified by
the server before the app consumes them."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import (
    CreditLedgerEntry, CreditPack, Payment, Plan, Subscription)
from backend.app.services.billing import gateways
from backend.app.services.billing.gateways import Verdict

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)
client = TestClient(app)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


class _FakeStore:
    def __init__(self):
        self.verdicts: dict[str, Verdict] = {}

    def paid(self, token):
        self.verdicts[token] = Verdict(status="paid", raw={"purchaseState": 0})

    def verify_receipt(self, payment, purchase_token, product_id):
        return self.verdicts.get(purchase_token, Verdict(status="failed", reason="not_found"))


@pytest.fixture
def store(monkeypatch):
    fake = _FakeStore()
    monkeypatch.setattr(gateways, "get_store_gateway", lambda name: fake)
    return fake


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    for key, value in (("MYKET_ACCESS_TOKEN", "m"), ("MYKET_RSA_PUBLIC_KEY", ""),
                       ("MYKET_PACKAGE_NAME", "ir.pandra.bot"),
                       ("BAZAAR_API_SECRET", "b"), ("BAZAAR_RSA_PUBLIC_KEY", ""),
                       ("BAZAAR_PACKAGE_NAME", "ir.pandra.bot")):
        monkeypatch.setattr(settings, key, value)
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True, limits={}))
    db.add(CreditPack(id="b50", key="bamboo-50", title_fa="۵۰ بامبو", credits=50,
                      price_rials=200_000,
                      gateway_skus={"myket": "bamboo_50", "bazaar": "bamboo_50"}))
    db.add(CreditPack(id="web", key="bamboo-web", title_fa="فقط وب", credits=5,
                      price_rials=1, gateway_skus={}))
    db.commit()
    db.close()
    yield


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _checkout(auth, channel="myket", pack="b50"):
    return client.post("/api/app/billing/checkout",
                       json={"credit_pack_id": pack, "channel": channel}, headers=auth)


def _verify(channel, order, token="tok-1", product="bamboo_50"):
    return client.post(f"/api/app/billing/{channel}/verify", json={
        "order": order, "product_id": product, "purchase_token": token,
        "payload": order, "package_name": "ir.pandra.bot"})


def _balance(auth) -> int:
    return client.get("/api/app/billing/me", headers=auth).json()["credits"]["balance"]


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_a_store_lists_only_packs_it_sells(channel):
    packs = client.get(f"/api/app/billing/plans?channel={channel}",
                       headers=_auth()).json()["credit_packs"]
    assert [p["id"] for p in packs] == ["b50"]


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_checkout_hands_back_the_apps_purchase_link(channel):
    res = _checkout(_auth(), channel)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["redirect_url"] == f"pandra://purchase?sku=bamboo_50&order={body['payment_id']}"


def test_a_repeated_checkout_reuses_the_open_order():
    auth = _auth()
    assert _checkout(auth).json()["payment_id"] == _checkout(auth).json()["payment_id"]


def test_a_pack_without_a_sku_for_this_store_cannot_be_bought_there():
    assert _checkout(_auth(), "myket", "web").status_code == 400


@pytest.mark.parametrize("channel", ["myket", "bazaar"])
def test_a_verified_pack_credits_bamboo_and_no_subscription(store, channel):
    auth = _auth()
    order = _checkout(auth, channel).json()["payment_id"]
    store.paid("tok-1")
    assert _verify(channel, order).status_code == 200
    assert _balance(auth) == 50
    db = _Session()
    try:
        assert db.query(Subscription).count() == 0
        assert db.get(Payment, order).status == "paid"
    finally:
        db.close()


def test_re_verifying_the_same_purchase_credits_it_once(store):
    auth = _auth()
    order = _checkout(auth).json()["payment_id"]
    store.paid("tok-1")
    assert _verify("myket", order).status_code == 200
    assert _verify("myket", order).status_code == 200
    assert _balance(auth) == 50


def test_the_same_token_on_a_second_order_of_the_same_learner_credits_once(store):
    auth = _auth()
    first = _checkout(auth).json()["payment_id"]
    store.paid("tok-1")
    _verify("myket", first)
    db = _Session()
    db.get(Payment, first).created_at = db.get(Payment, first).created_at.replace(year=2000)
    db.commit()
    db.close()
    second = _checkout(auth).json()["payment_id"]
    assert second != first
    assert _verify("myket", second).status_code == 200
    assert _balance(auth) == 50
    db = _Session()
    try:
        assert db.query(CreditLedgerEntry).filter_by(kind="purchase").count() == 1
    finally:
        db.close()


def test_one_purchase_token_cannot_credit_two_accounts(store):
    a, b = _auth("09120000001"), _auth("09120000002")
    store.paid("tok-1")
    _verify("myket", _checkout(a).json()["payment_id"])
    res = _verify("myket", _checkout(b).json()["payment_id"])
    assert res.status_code == 409
    assert _balance(b) == 0


def test_a_receipt_for_another_product_is_refused(store):
    order = _checkout(_auth()).json()["payment_id"]
    store.paid("tok-1")
    assert _verify("myket", order, product="1month").status_code == 400
    assert _verify("myket", order, product="bamboo_10").status_code == 400


def test_a_purchase_the_store_does_not_vouch_for_credits_nothing(store):
    auth = _auth()
    order = _checkout(auth).json()["payment_id"]
    res = _verify("myket", order, token="unknown")
    assert res.status_code == 422
    assert _balance(auth) == 0
```

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `venv/bin/python -m pytest backend/tests/test_billing_store_packs.py -q -p no:cacheprovider`
Expected: FAIL. `credit_packs` روی کانال فروشگاه خالی است و checkout ۴۰۰ «خرید بامبو از این نسخه هنوز ممکن نیست» می‌دهد.

- [ ] **Step 3: repository**

در `billing_repository.py`، `open_store_payment` را با این عوض کنید:

```python
    def open_store_payment(self, user_id: str, gateway: str, channel: str,
                           since: datetime, *, plan_id: Optional[str] = None,
                           credit_pack_id: Optional[str] = None) -> Optional[Payment]:
        """The learner's still-pending order for this plan or pack, if one was
        started recently: a second tap on "buy" reuses it instead of piling up
        orders. Exactly one of `plan_id` / `credit_pack_id` is given."""
        item = (Payment.credit_pack_id == credit_pack_id if credit_pack_id
                else Payment.plan_id == plan_id)
        return self.db.execute(
            select(Payment).where(
                Payment.user_id == user_id, item,
                Payment.gateway == gateway, Payment.channel == channel,
                Payment.status == "pending", Payment.created_at >= since)
            .order_by(Payment.created_at.desc())).scalars().first()
```

- [ ] **Step 4: BillingService**

۱) `_store_checkout` را عمومی کنید تا plan و pack را با یک کد بپذیرد:

```python
    def _store_checkout(self, user_id: str, channel: str, name: str, *, sku: Optional[str],
                        missing: str, **fields) -> tuple[Payment, str]:
        """A store purchase has no redirect: the app buys through the store's
        SDK. What the caller gets back instead is the link that opens the
        app's purchase screen, `pandra://purchase?sku=…&order=…`.

        The pending Payment's id is the `order`: the only thing that later says
        whose purchase this is, since the app that verifies it has no session.
        A uuid4, so it cannot be guessed — the verify endpoint takes no bearer
        token and relies on exactly that. `fields` is what the order buys
        (plan_id, or credit_pack_id + credits) and its display-only
        `amount_rials` — the store console owns the price it charges.
        """
        if not sku:
            raise bad_request(missing)
        # Idempotent: tapping "buy" twice (or retrying after a dropped
        # response) hands back the same pending order, not a second one.
        payment = self.repo.open_store_payment(
            user_id, name, channel, _now() - _OPEN_ORDER_WINDOW,
            plan_id=fields.get("plan_id"), credit_pack_id=fields.get("credit_pack_id"))
        if payment is None:
            payment = Payment(user_id=user_id, gateway=name, channel=channel,
                              status="pending", **fields)
            self.db.add(payment)
            self.db.commit()
            self.db.refresh(payment)
        link = f"pandra://purchase?sku={quote(sku, safe='')}&order={payment.id}"
        return payment, link
```

در `checkout`، صدا زدن قبلی `_store_checkout(user_id, plan, channel, name)` می‌شود:

```python
            return self._store_checkout(
                user_id, channel, name, sku=(plan.gateway_skus or {}).get(name),
                missing="این پلن در بازار تعریف نشده است.",
                plan_id=plan.id, amount_rials=plan.price_rials)
```

در `checkout_pack`، بلوک ِ `if name in gateways.STORE_GATEWAYS: raise bad_request(...)` و کامنتش می‌شود:

```python
        if name in gateways.STORE_GATEWAYS:
            return self._store_checkout(
                user_id, channel, name, sku=(pack.gateway_skus or {}).get(name),
                missing="این بستهٔ بامبو در این فروشگاه فروخته نمی‌شود.",
                credit_pack_id=pack.id, credits=pack.credits,
                amount_rials=pack.price_rials)
```

۲) در `verify_store_purchase`، از خط `payment = self.repo.payment_by_id_for_update(order)` تا قبل از `self._check_store_binding(...)` را با این عوض کنید:

```python
        payment = self.repo.payment_by_id_for_update(order)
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
            if not sku or product_id != sku:
                raise bad_request("این رسید برای پلن این سفارش نیست.")
            if name == "bazaar" and product_id not in gateways.BAZAAR_PRODUCT_IDS:
                # Includes Bazaar's own `trial_subscription`: never a paid plan.
                raise bad_request("این رسید برای پلن این سفارش نیست.")
            if name == "myket" and product_id not in gateways.MYKET_PRODUCT_IDS:
                raise bad_request("این رسید برای پلن این سفارش نیست.")
```

۳) پیام ۴۲۲ در شاخهٔ `verdict.status == "failed"`:

```python
            raise APIError(422, "PURCHASE_NOT_ACTIVE",
                           "فروشگاه این خرید را تأیید نکرد." if is_pack else
                           "فروشگاه این خرید را به‌عنوان اشتراک فعال تأیید نکرد.",
                           {"reason": verdict.reason})
```

۴) شاخهٔ `if payment.status == "paid":` (تأیید دوبارهٔ همان سفارش) یک guard برای بسته می‌گیرد:

```python
        if payment.status == "paid":
            if not is_pack:
                self._sync_store_subscription(payment, verdict.valid_until)
                payment.valid_until = verdict.valid_until
                payment.auto_renewing = verdict.auto_renewing
            self.db.commit()
            return payment
```

۵) سه خط ِ `sub = self.activate(...)`، `payment.status = "paid"` و `payment.subscription_id = sub.id` می‌شوند (spec: verify هم از `settle` می‌گذرد):

```python
        # One commit for both rows, as in `handle_callback`.
        self.settle(payment, ends_at=verdict.valid_until)
```

۶) در `_already_credited`، ۴۰۹ برای بسته کد و متن خودش را می‌گیرد، و sync فقط برای اشتراک انجام می‌شود:

```python
        if credited.user_id != payment.user_id:
            if payment.credit_pack_id:
                raise conflict("PURCHASE_OWNED_BY_ANOTHER_ACCOUNT",
                               "این خرید قبلاً برای حساب دیگری ثبت شده است.")
            raise conflict("SUBSCRIPTION_OWNED_BY_ANOTHER_ACCOUNT",
                           "این اشتراک قبلاً برای حساب دیگری ثبت شده است.")
        if not payment.credit_pack_id:
            self._sync_store_subscription(credited, verdict.valid_until)
```

(بقیهٔ متد بدون تغییر. docstring را با یک جمله به‌روز کنید: for a bamboo pack the same rule holds and nothing is credited again.)

- [ ] **Step 5: route**

در `list_plans`، خط `packs = [] if channel in gateways.STORE_CHANNELS else repo.purchasable_credit_packs()` و کامنتش می‌شود:

```python
    packs = repo.purchasable_credit_packs()
    if channel in gateways.STORE_CHANNELS:
        # A store sells only what its console defines: a plan with no SKU
        # there would show a buy button whose checkout can only answer 400.
        plans = [p for p in plans if (p.gateway_skus or {}).get(channel)]
        packs = [k for k in packs if (k.gateway_skus or {}).get(channel)]
```

(و بلوک ِ `if channel in gateways.STORE_CHANNELS:` ِ قبلی برای plans حذف شود تا دو بار تکرار نشود.)

- [ ] **Step 6: اجرا کنید و ببینید که پاس می‌شود**

Run: `venv/bin/python -m pytest backend/tests/test_billing_store_packs.py backend/tests/test_billing_credit_packs.py backend/tests/test_billing_bazaar.py backend/tests/test_billing_myket.py backend/tests/test_billing_api.py -q -p no:cacheprovider`
Expected: همه PASS.

> **توجه:** در فاز ۱، `test_a_store_channel_sells_no_bamboo_in_phase_one` و `test_a_store_channel_cannot_check_out_a_pack` در `test_billing_credit_packs.py` رفتار قدیمی را تست می‌کنند و حالا عمداً شکست می‌خورند.
> - اولی را حذف کنید. همین رفتار حالا در `test_a_store_lists_only_packs_it_sells` پوشش داده شده.
> - دومی را این‌طور بازنویسی کنید: بسته‌ای که SKU ِ مایکت ندارد روی مایکت ۴۰۰ می‌دهد. پک‌های fixture ِ آن فایل `gateway_skus` ندارند، پس فقط اسم و توضیح تست عوض می‌شود.

- [ ] **Step 7: Commit**

```bash
git add backend/app/repositories/billing_repository.py backend/app/services/billing/billing_service.py backend/app/api/routes/billing.py backend/tests/test_billing_store_packs.py backend/tests/test_billing_credit_packs.py
git commit -m "feat(billing): sell bamboo packs in Myket and Bazaar"
```

---

### Task 3: فرانت — خرید بسته داخل اپ

**Files:**
- Modify: `front/curve/src/shared/api/billingMappers.ts` (`bambooArrived`)
- Modify: `front/curve/src/shared/hooks/usePlanPurchase.ts`
- Modify: `front/curve/src/shared/components/Paywall.tsx`
- Modify: `front/curve/src/pages/Plans/PlansPage.tsx`، `front/curve/src/app/components/UpgradeSheet.tsx`
- Modify: `front/curve/src/pages/Profile/components/SettingsList.tsx`
- Test: `front/curve/scripts/api-mapping-check.ts`

**Interfaces:**
- Produces:
  - `bambooArrived(before: number, me: { credits?: { balance: number } }): boolean`
  - `PlanPurchase.pending: StorePurchase | null` با `StorePurchase { itemId: string; link: string; ... }`
  - `Paywall` prop جدید: `onBambooCredited?: (balance: number) => void`

- [ ] **Step 1: تست شکست‌خورنده**

در `api-mapping-check.ts`، `bambooArrived` را از `billingMappers.ts` import کنید و اضافه کنید:

```ts
check('a store pack counts as credited only once the balance grew', () => {
  assert.equal(bambooArrived(10, { credits: { balance: 60 } }), true)
  assert.equal(bambooArrived(10, { credits: { balance: 10 } }), false)
  assert.equal(bambooArrived(0, {}), false)
})
```

Run: `cd front/curve && npm run -s test:api` → FAIL (export نیست).

- [ ] **Step 2: mapper**

در `billingMappers.ts`:

```ts
/** A bamboo pack bought in the store app has landed: the balance grew past
 *  what it was when the purchase started. Unlike a plan, nothing else about
 *  the learner changes, so the balance is the only signal. */
export function bambooArrived(before: number, me: { credits?: { balance: number } }): boolean {
  return (me.credits?.balance ?? 0) > before
}
```

- [ ] **Step 3: `usePlanPurchase`**

`StorePurchase` و `credited` را با این عوض کنید:

```ts
/** A store purchase handed to the app, waiting for the learner to come back. */
export interface StorePurchase {
  /** The plan's or pack's id; the paywall shows the link only for it. */
  itemId: string
  /** `pandra://purchase?sku=…&order=…`, from checkout. */
  link: string
  /** Whether `GET /me` now shows this purchase landed. */
  landed: (me: BillingMe) => boolean
  /** Called with that `GET /me` when it has. */
  onLanded: (me: BillingMe) => void
}

function planLanded(planKey: string, before: BillingMe['plan']) {
  return (me: BillingMe) =>
    me.plan.key === planKey && (before.key !== planKey || me.plan.ends_at !== before.ends_at)
}
```

امضای hook یک callback اختیاری دوم می‌گیرد:

```ts
export function usePlanPurchase(
  channel: string,
  onCredited: (plan: BillingMe['plan']) => void,
  onBambooCredited?: (balance: number) => void,
): PlanPurchase {
```

(یک ref مثل `onCreditedRef` برای `onBambooCredited` هم بسازید.) در `buy` (شاخهٔ store):

```ts
          setPending({
            itemId: plan.id, link: redirect_url,
            landed: planLanded(plan.key, me.plan),
            onLanded: (now) => onCreditedRef.current(now.plan),
          })
```

`buyPack` حالا مثل `buy` دو شاخه دارد:

```ts
  const buyPack = useCallback(
    async (pack: CreditPack) => {
      if (buyingId) return
      setBuyingId(pack.id)
      try {
        if (store) {
          const [{ redirect_url }, me] = await Promise.all([
            billingApi.checkoutPack(pack.id, channel),
            billingApi.getMe(),
          ])
          const before = me.credits?.balance ?? 0
          setPending({
            itemId: pack.id, link: redirect_url,
            landed: (now) => bambooArrived(before, now),
            onLanded: (now) => onBambooCreditedRef.current?.(now.credits?.balance ?? 0),
          })
          setBuyingId(null)
        } else {
          const { redirect_url } = await billingApi.checkoutPack(pack.id, channel)
          window.location.href = redirect_url
        }
      } catch (e) {
        toast.show(errorMessage(e, 'شروع خرید ناموفق بود.'))
        setBuyingId(null)
      }
    },
    [buyingId, store, channel, toast],
  )
```

و در effect ِ بررسی پس از برگشت، `credited(pending!, me.plan)` می‌شود:

```ts
        if (pending!.landed(me)) {
          setPending(null)
          pending!.onLanded(me)
          return
        }
```

doc comment ِ `buyPack` در interface را به‌روز کنید: در فروشگاه دو مرحله‌ای مثل پلن، روی وب redirect. doc comment ِ کل hook هم یک جمله بگیرد: بسته با بیشتر شدن موجودی بامبو تشخیص داده می‌شود.

- [ ] **Step 4: `Paywall`**

- `pendingFor`: هر جا `purchase.pending.planId` آمده، `purchase.pending.itemId` بنویسید.
- شرط نمایش لینک دوم: `purchase.pending && purchase.pending.itemId === (selectedPack?.id ?? selected?.id)`.
- prop ِ `onBambooCredited?: (balance: number) => void` را اضافه کنید و به `usePlanPurchase(channel, onCredited, onBambooCredited)` بدهید.

- [ ] **Step 5: صفحه‌ها**

- **`PlansPage`:**
  - `onBambooCredited={(balance) => { toast.show(`موجودی بامبوی شما ${formatBamboo(balance)} شد.`); void res.reload() }}`
  - `formatBamboo` را import کنید.
- **`UpgradeSheet`:**
  - `onBambooCredited={(balance) => { toast.show(`موجودی بامبوی شما ${formatBamboo(balance)} شد.`); close() }}`
- **`SettingsList`:**
  - حالا هر کانالی بامبو می‌فروشد، پس `featureUsageLine(...)` دیگر `!isStoreChannel(billingChannel())` نمی‌گیرد. پیش‌فرض true است.
  - importهایی را که بی‌استفاده می‌شوند حذف کنید.

- [ ] **Step 6: چک‌ها**

Run: `cd front/curve && npm run -s test:api && npx tsc -b && npm run -s lint && npm run -s test:rtl`
Expected: پاس (۵۹ assertion). lint نباید warning ِ جدیدی داشته باشد.

- [ ] **Step 7: Commit**

```bash
git add front/curve/src/shared/api/billingMappers.ts front/curve/src/shared/hooks/usePlanPurchase.ts front/curve/src/shared/components/Paywall.tsx front/curve/src/pages/Plans/PlansPage.tsx front/curve/src/app/components/UpgradeSheet.tsx front/curve/src/pages/Profile/components/SettingsList.tsx front/curve/scripts/api-mapping-check.ts
git commit -m "feat(web): buy bamboo packs in the Android app"
```

---

### Task 4: اپ — پذیرش SKU ِ بامبو (هر دو flavor)

**دایرکتوری:** worktree ِ اپ (جدول «محیط کار»).

**Files:**
- Modify: `android/app/src/main/kotlin/ir/pandra/bot/billing/StoreCatalog.kt`
- Modify: `android/app/src/main/kotlin/ir/pandra/bot/billing/PurchaseLink.kt`
- Modify: `android/app/src/main/kotlin/ir/pandra/bot/billing/PurchaseActivity.kt` (فقط خط `PurchaseLink.parse`)
- Test: `android/app/src/test/kotlin/ir/pandra/bot/billing/StoreCatalogTest.kt`، `PurchaseLinkTest.kt`

**Interfaces:**
- Produces:
  - `StoreCatalog.BAMBOO_PREFIX = "bamboo_"`
  - `StoreCatalog.isConsumable(sku: String): Boolean`
  - `StoreCatalog.allows(channel, sku)` حالا SKU ِ بامبو را برای کانال‌های شناخته‌شده می‌پذیرد.
  - `PurchaseLink.parse(url, allows: ((String) -> Boolean)? = null)`

- [ ] **Step 1: تست‌ها**

به `StoreCatalogTest.kt`:

```kotlin
    @Test
    fun `both stores sell bamboo packs`() {
        assertTrue(StoreCatalog.allows("bazaar", "bamboo_50"))
        assertTrue(StoreCatalog.allows("myket", "bamboo_50"))
        assertTrue(StoreCatalog.isConsumable("bamboo_50"))
        assertFalse(StoreCatalog.isConsumable("1month"))
    }

    @Test
    fun `the bare prefix and unknown stores are not bamboo`() {
        assertFalse(StoreCatalog.allows("bazaar", "bamboo_"))
        assertFalse(StoreCatalog.isConsumable("bamboo_"))
        assertFalse(StoreCatalog.allows("somewhere-else", "bamboo_50"))
    }
```

به `PurchaseLinkTest.kt`:

```kotlin
    @Test
    fun `a predicate decides which products are ours`() {
        val allows = { sku: String -> sku == "bamboo_50" }
        assertEquals(
            PurchaseLink("bamboo_50", "ord_1"),
            PurchaseLink.parse("pandra://purchase?sku=bamboo_50&order=ord_1", allows),
        )
        assertNull(PurchaseLink.parse("pandra://purchase?sku=1month&order=ord_1", allows))
    }
```

(اگر تستی در `PurchaseLinkTest` با `allowedSkus = setOf(...)` صدا زده شده، آرگومانش را به `{ it in setOf(...) }` تبدیل کنید.)

- [ ] **Step 2: اجرا کنید و ببینید که شکست می‌خورد**

Run: `cd <worktree>/android && ./gradlew :app:testBazaarDebugUnitTest :app:testMyketDebugUnitTest -q`
Expected: FAIL (`Unresolved reference: isConsumable`).

- [ ] **Step 3: پیاده‌سازی**

`StoreCatalog.kt`، داخل object:

```kotlin
    /**
     * A bamboo pack: a consumable one-off product, sold by every store. The
     * prefix is the whole rule, and the backend holds the same one
     * (`gateways.is_bamboo_sku`), so a pack SKU never needs listing here.
     */
    const val BAMBOO_PREFIX = "bamboo_"

    fun isConsumable(sku: String): Boolean =
        sku.startsWith(BAMBOO_PREFIX) && sku.length > BAMBOO_PREFIX.length

    fun allows(channel: String, sku: String): Boolean =
        sku in skus(channel) || (channel in SKUS && isConsumable(sku))
```

(تعریف قدیمی `allows` حذف شود. docstring ِ object یک جمله بگیرد: and every store also sells bamboo packs, see [isConsumable].)

`PurchaseLink.kt`:
- امضا: `fun parse(url: String?, allows: ((String) -> Boolean)? = null): PurchaseLink?`
- خط بررسی: `if (allows != null && !allows(sku)) return null`
- doc: «With [allows] set, a product it refuses is not ours either.»
- خط اول docstring ِ کلاس از «to start a Bazaar subscription» به «to start a store purchase» تغییر کند.

`PurchaseActivity.kt`:

```kotlin
        val link = PurchaseLink.parse(intent.dataString) {
            StoreCatalog.allows(BuildConfig.STORE_CHANNEL, it)
        }
```

- [ ] **Step 4: اجرا کنید و ببینید که پاس می‌شود**

Run: همان دستور Step 2 → BUILD SUCCESSFUL.

- [ ] **Step 5: Commit** (در worktree ِ اپ)

```bash
git add android/app/src/main/kotlin/ir/pandra/bot/billing/StoreCatalog.kt android/app/src/main/kotlin/ir/pandra/bot/billing/PurchaseLink.kt android/app/src/main/kotlin/ir/pandra/bot/billing/PurchaseActivity.kt android/app/src/test/kotlin/ir/pandra/bot/billing/StoreCatalogTest.kt android/app/src/test/kotlin/ir/pandra/bot/billing/PurchaseLinkTest.kt
git commit -m "feat(billing): accept bamboo packs from both stores"
```

---

### Task 5: اپ — خرید و consume ِ بسته در بازار

**Files:**
- Modify: `android/app/src/bazaar/kotlin/ir/pandra/bot/billing/BazaarBillingProvider.kt`

**Interfaces:**
- Consumes (از Task 4): `StoreCatalog.isConsumable(sku)`
- Produces: `BazaarBillingProvider.complete(receipt, callback)`. برای بسته `consumeProduct` را صدا می‌زند و برای اشتراک بلافاصله تمام می‌شود.

Poolakey 2.2.0 (از `javap` تأیید شده):
- `purchaseProduct(registry, PurchaseRequest, PurchaseCallback.() -> Unit)`
- `getPurchasedProducts(PurchaseQueryCallback.() -> Unit)`
- `consumeProduct(purchaseToken: String, ConsumeCallback.() -> Unit)` با `consumeSucceed {}` و `consumeFailed { t -> }`

- [ ] **Step 1: پیاده‌سازی**

۱) docstring ِ کلاس: پاراگراف اول («These are subscriptions, so the flow is subscribeProduct and nothing else…») را با این عوض کنید:

```kotlin
 * Two kinds of product. A plan is a subscription: `subscribeProduct`, and it
 * is never consumed — consuming would throw the subscription away. A bamboo
 * pack ([StoreCatalog.isConsumable]) is a one-off product: `purchaseProduct`,
 * and it is consumed in [complete], only after the backend credited it — so a
 * process that dies in between finds the pack still owned on the next launch
 * and re-sends it, which the backend answers without crediting twice.
```

۲) در `owned(...)`:

```kotlin
    private fun owned(payment: Payment, link: PurchaseLink, callback: BillingProvider.Callback) {
        // connect() is async: the student may have swiped this away already.
        if (activity.isFinishing || activity.isDestroyed) return
        val consumable = StoreCatalog.isConsumable(link.sku)
        val query: (PurchaseQueryCallback.() -> Unit) -> Unit =
            if (consumable) payment::getPurchasedProducts else payment::getSubscribedProducts
        query {
            querySucceed { purchases ->
                // PURCHASED only: a refunded product is one Bazaar will sell
                // again, and re-sending it for verification instead would
                // leave the student unable to buy.
                val owned = purchases.firstOrNull {
                    it.productId == link.sku && it.purchaseState == PurchaseState.PURCHASED
                }
                // A restored purchase carries the order it was first bought
                // with, not this link's, so it is not held to this link's order.
                if (owned != null) callback.onPurchased(owned.toReceipt())
                else buy(payment, link, consumable, callback)
            }
            queryFailed { throwable ->
                Log.w(TAG, "could not list owned products; buying anyway", throwable)
                buy(payment, link, consumable, callback)
            }
        }
    }
```

(import ِ `ir.cafebazaar.poolakey.callback.PurchaseQueryCallback`.)

۳) `subscribe(...)` به `buy(...)` تغییر نام می‌دهد و پارامتر `consumable` می‌گیرد:

```kotlin
    private fun buy(
        payment: Payment,
        link: PurchaseLink,
        consumable: Boolean,
        callback: BillingProvider.Callback,
    ) {
        val request = PurchaseRequest(productId = link.sku, payload = link.order)
        val flow: PurchaseCallback.() -> Unit = {
            failedToBeginFlow { throwable ->
                Log.w(TAG, "could not open Bazaar", throwable)
                callback.onFailed(BillingFailure.COULD_NOT_START, throwable)
            }
            purchaseSucceed { purchase ->
                val receipt = purchase.toReceipt()
                // Bazaar's answer must be for the order this link started.
                if (receipt.belongsTo(link)) callback.onPurchased(receipt)
                else callback.onFailed(BillingFailure.PAYLOAD_MISMATCH)
            }
            // Backing out of Bazaar's sheet is an ordinary outcome, not an error.
            purchaseCanceled { callback.onCanceled() }
            purchaseFailed { throwable ->
                Log.w(TAG, "purchase failed", throwable)
                callback.onFailed(BillingFailure.PURCHASE_FAILED, throwable)
            }
        }
        val registry = activity.activityResultRegistry
        if (consumable) payment.purchaseProduct(registry, request, flow)
        else payment.subscribeProduct(registry, request, flow)
    }
```

(import ِ `ir.cafebazaar.poolakey.callback.PurchaseCallback`.)

۴) `complete` (جدید؛ قبلاً پیش‌فرض interface بود):

```kotlin
    override fun complete(
        receipt: PurchaseReceipt,
        callback: BillingProvider.CompletionCallback,
    ) {
        // A subscription is never consumed; only a bamboo pack is.
        if (!StoreCatalog.isConsumable(receipt.productId)) {
            callback.onCompleted()
            return
        }
        val payment = payment
        if (payment == null || connection == null) {
            callback.onFailed(IllegalStateException("Bazaar connection is gone before consume"))
            return
        }
        payment.consumeProduct(receipt.purchaseToken) {
            consumeSucceed { callback.onCompleted() }
            consumeFailed { throwable ->
                // The pack stays owned; the next launch re-sends it, and the
                // backend answers it without crediting twice.
                Log.w(TAG, "consume failed", throwable)
                callback.onFailed(throwable)
            }
        }
    }
```

۵) در `disconnect()`، `payment = null` هم اضافه شود.

- [ ] **Step 2: کامپایل و تست**

Run: `cd <worktree>/android && ./gradlew :app:compileBazaarDebugKotlin :app:testBazaarDebugUnitTest :app:testMyketDebugUnitTest -q`
Expected: BUILD SUCCESSFUL.

> این provider به Android و Poolakey وابسته است و تست واحد ندارد. صحت آن با کامپایل و با تست دستی روی دستگاه (بخش «بعد از اجرا») سنجیده می‌شود.

- [ ] **Step 3: Commit**

```bash
git add android/app/src/bazaar/kotlin/ir/pandra/bot/billing/BazaarBillingProvider.kt
git commit -m "feat(billing): buy and consume bamboo packs through Bazaar"
```

---

### Task 6: spec و تأیید نهایی

- [ ] **Step 1: spec**

در `docs/superpowers/specs/2026-10-07-pay-as-you-go-design.md`:
- **تصمیم‌های محصولی:** این خط را اضافه کنید: «چالش روزانه فقط در پلن‌هاست و هیچ‌وقت با بامبو فروخته نمی‌شود.» در فهرست ویژگی‌های قفلِ قابل باز شدن با بامبو، «چالش روزانه» را حذف کنید.
- **بخش ۳ (مایکت و بازار):**
  - به‌جای `&type=inapp`، قانون پیشوند `bamboo_` را بنویسید.
  - endpoint ِ تأییدشدهٔ بازار را بنویسید: `validate/<package>/inapp/<sku>/purchases/<token>/` با همان header.
  - `consumptionState` نادیده گرفته می‌شود.

```bash
git add -f docs/superpowers/specs/2026-10-07-pay-as-you-go-design.md
git commit -m "docs(spec): stores sell bamboo; daily challenge is plan-only"
```

- [ ] **Step 2: تأیید**

- backend: `venv/bin/python -m pytest backend/tests -q -p no:cacheprovider 2>&1 | grep '^FAILED' | sed 's/ - .*//' | sort | diff docs/superpowers/plans/2026-10-07-pay-as-you-go-phase1.baseline.txt -` → خروجی خالی
- فرانت: `npm run -s test:api && npx tsc -b && npm run -s lint && npm run -s build`
- اپ: `./gradlew :app:testBazaarDebugUnitTest :app:testMyketDebugUnitTest -q`

## بعد از اجرا (با کاربر)

- **پنل مایکت و پنل بازار:** محصولات **مصرفی** با شناسهٔ `bamboo_<n>` بسازید، با قیمت یکسان با `price_rials` ِ بسته.
- **پنل ادمین:** برای هر بسته `gateway_skus = {"myket": "bamboo_<n>", "bazaar": "bamboo_<n>"}` را وارد کنید.
- **تست روی دستگاه، برای هر فروشگاه:**
  - خرید
  - برگشت به صفحه و «موجودی بامبو … شد»
  - kill کردن اپ بین تأیید و consume، و بازگرداندن بدون اعتبار دوباره
- **merge:** برنچ اپ از `codex/myket-release` ساخته شده است. merge به `main` همراه با خود Myket انجام می‌شود.
