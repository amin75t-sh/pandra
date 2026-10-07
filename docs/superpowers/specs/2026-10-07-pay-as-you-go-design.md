# طراحی پرداخت به‌ازای مصرف: «بامبو»

تاریخ: ۲۰۲۶-۱۰-۰۷ — برنچ: `feat/pay-as-you-go` (از `develop` @ 32cf69d)
پیش‌زمینه: `2026-10-07-pay-as-you-go-readiness.md` و `2026-09-22-paywall-design.md`

## هدف

دانش‌آموزی که اشتراک ماهانه نمی‌خرد هم بتواند پول بدهد. چنین دانش‌آموزی
معمولاً فقط شب امتحان یا چند روز اپ را لازم دارد. پس کنار اشتراک، یک راه خرید
دوم ساخته می‌شود: **بستهٔ بامبو**. بامبو اعتباری است که بعد از تمام شدن سهمیهٔ
رایگان، به‌ازای هر استفاده کم می‌شود.

## تصمیم‌های محصولی (ورودی این طراحی)

- **واحد:** اعتبار ثابت به‌ازای هر استفاده از یک ویژگی (`FEATURE_KEYS`)، نه
  توکن LLM. قیمت هر ویژگی را ادمین در پنل تعیین می‌کند.
- **نام در UI:** «بامبو». آیکون آن از «سکهٔ پاندا»ی XP جداست و فعلاً در هدر
  نمایش داده نمی‌شود. در کد نامش `credits` است.
- **با اشتراک فعال، بامبو مصرف نمی‌شود.** اشتراک دقیقاً مثل امروز کار می‌کند؛
  وقتی سهمیه‌اش تمام شود، کاربر قفل می‌شود.
- **بدون اشتراک:** اول سهمیهٔ پلن رایگان مصرف می‌شود و بعد بامبو.
- **ویژگی‌هایی که در پلن رایگان قفل‌اند** (یادگیری تطبیقی، خواندن تصویر، …)
  اگر قیمت بامبویی داشته باشند، با بامبو باز می‌شوند.
- **چالش روزانه فقط در پلن‌هاست** و هیچ‌وقت با بامبو فروخته نمی‌شود (تصمیم
  محصول؛ `CREDIT_CHARGEABLE_KEYS` در `features.py` آن را بیرون نگه می‌دارد).
- **کانال‌های فروش:** زرین‌پال (وب/PWA)، مایکت و بازار.
- **انقضا:** بامبو منقضی نمی‌شود.
- **خرید بامبو در حین اشتراک مجاز است.** بامبو می‌ماند و بعد از پایان اشتراک
  مصرف می‌شود.

## فازها

هر فاز جدا قابل ادغام است:

1. **هسته:** مدل داده، منطق مصرف و بازگشت، زرین‌پال، پنل ادمین، فرانت وب.
2. **مایکت:** بک‌اند. باید بررسی شود که اپ روی `codex/myket-release` SKU
   جدید را قبول می‌کند.
3. **بازار:** آداپتر خرید درون‌برنامه‌ای در بک‌اند، به‌اضافهٔ خرید consumable
   در اپ اندروید (`app/pandra_bot`، ریپوی جدا).

---

## ۱. مدل داده

### جدول‌های جدید

این جدول‌ها را `create_all()` کامل می‌سازد و مهاجرت لازم ندارند. همه در
`backend/app/models/billing.py` تعریف می‌شوند.

**`credit_packs`**: بسته‌هایی که ادمین تعریف می‌کند.

| ستون | نوع | توضیح |
|---|---|---|
| `id` | String(36) PK | uuid |
| `key` | String(40) یکتا | |
| `title_fa` | String(80) | مثلاً «۵۰ بامبو» |
| `credits` | Integer > 0 | |
| `price_rials` | Integer > 0 | برای فروشگاه‌ها فقط نمایشی است (همان قاعدهٔ `Plan`) |
| `gateway_skus` | JSON | `{"myket": "bamboo_50", "bazaar": "bamboo_50"}` |
| `is_archived` | Boolean | |
| `sort_order` | Integer | |
| `created_at` / `updated_at` | DateTime | |

**`credit_balances`**: برای هر کاربر یک ردیف.

| ستون | نوع |
|---|---|
| `user_id` | String(36) PK، FK به `users` با `ondelete=CASCADE` |
| `balance` | Integer، پیش‌فرض ۰ |
| `updated_at` | DateTime |

**`credit_ledger`**: دفتر حسابرسی که فقط به آن اضافه می‌شود.

| ستون | نوع | توضیح |
|---|---|---|
| `id` | String(36) PK | |
| `user_id` | String(36)، FK به `users`، index | |
| `delta` | Integer | مثبت یا منفی |
| `kind` | String(12) | `purchase` / `spend` / `refund` / `grant` |
| `feature_key` | String(40)، nullable | برای `spend` و `refund` |
| `ref` | String(64)، nullable | برای `spend` و `refund` |
| `payment_id` | String(36)، nullable | برای `purchase` |
| `note` | String(200)، nullable | برای `grant`؛ دلیل پشتیبانی |
| `created_at` | DateTime | |

قیدهای یکتایی:
- `uq_credit_ledger_kind_ref (kind, ref)`: یک `ref` نه دو بار شارژ می‌شود و نه
  دو بار برمی‌گردد. در هر دو SQLite و Postgres، `NULL` در یکتایی برابر حساب
  نمی‌شود، پس ردیف‌های `purchase` و `grant` که `ref` ندارند تداخلی ندارند.
- `uq_credit_ledger_payment (payment_id)`: یک پرداخت دو بار بامبو نمی‌دهد.

**`feature_credit_prices`**

| ستون | نوع |
|---|---|
| `feature_key` | String(40) PK، که باید در `FEATURE_KEYS` باشد |
| `credits` | Integer > 0 |

اگر ویژگی‌ای ردیف نداشته باشد، با بامبو قابل خرید نیست.

### تغییر در `payments`

- ستون‌های جدید `credit_pack_id` (String(36)، nullable) و `credits` (Integer،
  nullable؛ snapshot تعداد بامبوی بسته هنگام checkout) که `_sync_missing_columns`
  خودش اضافه می‌کند. snapshot نمی‌تواند در `raw` باشد، چون `handle_callback`
  قبل از تسویه `payment.raw = verdict.raw` می‌نویسد.
- **`plan_id` باید nullable شود.** `_sync_missing_columns` این کار را نمی‌کند،
  پس یک مهاجرت یک‌بارهٔ امن به اسم `_relax_payment_plan_id(bind)` در
  `database.py` اضافه می‌شود، به همان الگوی `_drop_legacy_tutor_session_unique`:
  - Postgres: اگر ستون NOT NULL است، `ALTER TABLE payments ALTER COLUMN plan_id DROP NOT NULL`.
  - SQLite (فقط dev): بازسازی جدول با فهرست صریح ستون‌ها، مثل بازسازی
    `tutor_sessions`، همراه با بازسازی index و قیدهای یکتایی.
  - اگر ستون از قبل nullable باشد، هیچ کاری نمی‌کند.
- مدل: `plan_id: Mapped[Optional[str]]`.
- **قانون:** هر `Payment` دقیقاً یکی از `plan_id` یا `credit_pack_id` را دارد.
  این را `BillingService` هنگام ساختن ردیف تضمین می‌کند. کدهایی که
  `payment.plan_id` را می‌خوانند (`activate`، `verify_store_purchase`،
  `open_store_payment`، `PaymentView`) باید حالت بسته را هم پوشش دهند.

### قانون یکپارچگی

- هر تغییر `balance` و ردیف دفترِ متناظرش در **یک تراکنش** نوشته می‌شوند.
- `balance` همیشه برابر `SUM(credit_ledger.delta)` همان کاربر است و یک تست
  این را بررسی می‌کند.
- **کسر:** `UPDATE credit_balances SET balance = balance - :c, updated_at = :now
  WHERE user_id = :u AND balance >= :c`. اگر `rowcount == 0` باشد، یعنی بامبوی
  کافی نیست. این روی هر دو دیتابیس اتمیک است: دو درخواست همزمان که فقط یکی‌شان
  جا دارد، نمی‌توانند هر دو رد شوند.
- **افزایش:** UPSERT روی `credit_balances` با الگوی `_insert()` در
  `BillingRepository`.

---

## ۲. منطق مصرف (`EntitlementService`)

کد بامبو در یک ماژول جدا، `services/billing/credit_service.py` (کلاس
`CreditService`)، قرار می‌گیرد: موجودی، کسر، بازگشت، اعطا و قیمت.
`EntitlementService` فقط تصمیم می‌گیرد هر شارژ از کدام منبع برود.

### `check(user_id, key)`: پیش‌بررسی

1. **اشتراک فعال دارد:** دقیقاً مثل امروز.
2. **اشتراک ندارد:** سقف‌ها از پلن رایگان خوانده می‌شوند. اگر ویژگی در پلن
   رایگان باشد و سهمیه‌اش باقی باشد، اجازه دارد.
3. **در غیر این صورت:** اگر `price = feature_credit_prices[key]` وجود داشته
   باشد و `balance >= price` باشد، اجازه دارد.
4. **در غیر این صورت ۴۰۲** با همان کدهای فعلی (`PLAN_REQUIRED` /
   `QUOTA_EXCEEDED`)، تا فرانت فعلی نشکند. به `details` اضافه می‌شود:
   - `credit_price`: عدد، یا `null` وقتی ویژگی با بامبو قابل خرید نیست.
   - `credit_balance`: موجودی فعلی.

   برای کاربر با اشتراک فعال این دو فیلد اضافه نمی‌شوند، چون برای او بامبو
   راه‌حل نیست.

### `consume(user_id, key, ref=None) -> None`: بعد از موفق شدن کار

- **با اشتراک:** مثل امروز.
- **بدون اشتراک:**
  1. اگر ویژگی در پلن رایگان باشد، همان مسیر فعلی اجرا می‌شود: `bump` اتمیک و
     سپس مقایسه با سقف. اگر زیر سقف بود، تمام است.
  2. اگر سقف رد شد، `bump` با مقدار منفی برگردانده می‌شود. اگر ویژگی در پلن
     رایگان نبود، `bump`ی هم انجام نمی‌شود. بعد
     `CreditService.spend(user_id, key, price, ref or uuid4())` اجرا می‌شود:
     کسر شرطی به‌اضافهٔ ردیف `spend` در یک تراکنش.
  3. اگر قیمت نداشت یا بامبو کافی نبود، `check()` فراخوانی می‌شود تا ۴۰۲ را با
     همان منطق «دیرترین reset» و فیلدهای بامبو بدهد.
- اگر `ref` تکراری باشد، یکتایی `(spend, ref)` نقض می‌شود: rollback و ۴۰۹.
  در عمل این اتفاق نمی‌افتد، چون هر `ref` به یک کار تعلق دارد.

### `refund(user_id, key, day=None, ref=None)`

- **اگر `ref` داده شده و در دفتر یک `spend` با این `ref` هست:** ردیف `refund`
  با همان `ref` و `delta = +price` (همان مقدار کسرشده، از ردیف `spend`) ثبت و
  موجودی زیاد می‌شود. اگر `refund` از قبل وجود داشته باشد، یکتایی
  `(refund, ref)` آن را بی‌اثر می‌کند: `IntegrityError` گرفته می‌شود و فقط لاگ
  می‌شود.
- **در غیر این صورت:** مثل امروز، `bump(-amount)` روی شمارندهٔ همان `day`.
- منبع شارژ از دفتر خوانده می‌شود، نه از وضعیت فعلی کاربر. پس اگر اشتراک بین
  شارژ و بازگشت عوض شود، بازگشت باز هم به منبع درست می‌رود.

### تغییر در call siteها

فقط سه جایی که بازگشت دارند `ref` می‌گیرند. بقیهٔ `consume`ها تغییر نمی‌کنند و
`ref` خودکار می‌گیرند.

| محل | `ref` |
|---|---|
| `tutor.py`، استریم پیام | `uuid4()` که قبل از `consume` ساخته و در `_refund` نگه داشته می‌شود |
| `tutor.py`، `accept_roadmap` و `_build_roadmap_and_refund_on_failure` | `f"accept-roadmap:{uuid4()}"` که در route ساخته و به background task داده می‌شود (یک پیشنهاد می‌تواند دوباره پذیرفته شود؛ `message_id` تکراری می‌شد) |
| `adaptive_learning.py`، `generate_roadmap` و `lesson_stage`، و `adaptive_jobs._refund_reserved_unit` | `f"job:{job.id}"` |

### `snapshot()`، یعنی پاسخ `GET /billing/me`

اضافه می‌شود:
- `credits: {"balance": n}`
- برای هر ویژگی `credit_price` (عدد یا `null`)

---

## ۳. جریان خرید

### API

- `POST /billing/checkout`: `CheckoutRequest` یک فیلد `credit_pack_id:
  Optional[str]` می‌گیرد و `plan_id` اختیاری می‌شود. اگر هر دو یا هیچ‌کدام پر
  باشند، ۴۰۰ (`BAD_REQUEST`؛ `main.py` خطای validation را ۴۰۰ برمی‌گرداند).
- `GET /billing/plans`: یک فهرست `credit_packs` هم برمی‌گرداند (بسته‌های
  بایگانی‌نشده، مرتب با `sort_order`). روی کانال فروشگاه فقط بسته‌هایی که برای
  آن فروشگاه SKU دارند برمی‌گردند.

### نقطهٔ مشترک: `activate`

`BillingService` یک متد `settle(payment, ends_at=None)` می‌گیرد که مسیر را
انتخاب می‌کند:
- **`payment.credit_pack_id`:** `CreditService.grant_purchase(payment)`. ردیف
  `purchase` با `delta = pack.credits` و `payment_id` در دفتر ثبت و موجودی
  زیاد می‌شود. مقدار بامبو هنگام checkout از بسته در `payment.credits` ثبت
  می‌شود تا ویرایش بسته در پنل، خریدِ در جریان را تغییر ندهد. این متد commit نمی‌کند؛
  caller با `payment.status = "paid"` یکجا commit می‌کند، همان قاعدهٔ `activate`.
- **در غیر این صورت:** همان `activate()` فعلی.

`handle_callback` و `verify_store_purchase` به‌جای `activate` متد `settle` را
صدا می‌زنند.

### زرین‌پال

`checkout` برای بسته یک `Payment` با `credit_pack_id`،
`amount_rials = pack.price_rials` و `credits = pack.credits` می‌سازد. در فاز ۱،
checkout بسته روی کانال فروشگاه ۴۰۰ می‌دهد و `GET /plans` روی کانال فروشگاه
بسته‌ای برنمی‌گرداند. callback و
بررسی مبلغ تغییری نمی‌کنند.

### مایکت (فاز ۲)

- `_store_checkout` برای بسته، SKU را از `pack.gateway_skus` می‌خواند.
  `open_store_payment` به‌جای `plan_id` با `credit_pack_id` جست‌وجو می‌کند.
- **فهرست مجاز SKU:** `MYKET_PRODUCT_IDS` و `BAZAAR_PRODUCT_IDS` فقط شامل
  اشتراک‌ها هستند. یک قاعده اضافه می‌شود: **SKU بسته‌ها با `bamboo_` شروع
  می‌شود.** پنل ادمین این را هنگام ذخیره بررسی می‌کند و گیت‌وی‌ها
  `product_id in *_PRODUCT_IDS or product_id.startswith("bamboo_")` را
  می‌پذیرند. محافظت از `trial_subscription` سر جایش می‌ماند.
- در `verify_store_purchase` مقایسهٔ `product_id` با SKU، از پلن یا از بسته،
  هر کدام که پرداخت به آن تعلق دارد، انجام می‌شود.
- جلوگیری از ثبت دوباره همان `purchase_token_hash` فعلی است.
  `_already_credited` و `_sync_store_subscription` مخصوص اشتراک‌اند: برای بسته،
  توکن تکراریِ همان کاربر همان `Payment` قبلی را برمی‌گرداند، بدون بامبوی
  اضافه؛ توکن تکراریِ کاربر دیگر ۴۰۹ می‌گیرد.

### بازار (فاز ۳)

- `BazaarGateway.verify_receipt` برای SKU ِ بامبو به `_verify_inapp` می‌رود:
  `GET .../devapi/v2/api/validate/<package>/inapp/<sku>/purchases/<token>/` با
  همان header ِ `CAFEBAZAAR-PISHKHAN-API-SECRET` (تأییدشده از مستندات بازار).
  `kind` باید `androidpublisher#inappPurchase` باشد؛ `purchaseState` ۰ یعنی
  پرداخت‌شده و ۱ یعنی refund. `consumptionState` تصمیمی نمی‌گیرد و فقط در `raw`
  می‌ماند، چون تأیید ما قبل از consume است و مستندات بازار معنای ۰/۱ آن را
  برعکسِ Google تعریف کرده.
- **تشخیص بسته با پیشوند است، نه پارامتر لینک.** لینک checkout همان
  `pandra://purchase?sku=…&order=…` است. SKUای که با `bamboo_` (و دست‌کم یک
  نویسهٔ بعدش) شروع شود consumable است؛ backend (`gateways.is_bamboo_sku`) و
  اپ (`StoreCatalog.isConsumable`) همین یک قانون را دارند.
- اپ اندروید: `BazaarBillingProvider` برای بسته `getPurchasedProducts` و
  `purchaseProduct` را صدا می‌زند و در `complete()` — یعنی فقط بعد از پاسخ ۲xx
  سرور — `consumeProduct` می‌کند. بستهٔ خریده‌شده اما consume‌نشده در اجرای بعدی
  دوباره برای تأیید فرستاده می‌شود و سرور آن را بدون اعتبار دوباره جواب می‌دهد.
  مایکت همین الان همه‌چیز را consume می‌کند و فقط `StoreCatalog` باید SKU را
  بپذیرد.

---

## ۴. پنل ادمین

زیر `DropDown("اشتراک و پرداخت")`:

- **`CreditPackView`:** ساختن و ویرایش. `credits > 0`، `price_rials > 0`،
  کلیدهای `gateway_skus` فقط `myket` و `bazaar`، و مقدارها با `bamboo_` شروع
  می‌شوند. حذف نداریم، فقط `is_archived`.
- **`FeatureCreditPriceView`:** `feature_key` باید در `FEATURE_KEYS` باشد،
  وگرنه هنگام ذخیره خطا می‌دهد؛ همان الگوی `PlanView`. `credits > 0`.
- **`CreditBalanceView`:** `ReadOnlyView`.
- **اعطای دستی (در همان `CreditLedgerView`، که فقط «ساختن» دارد و ویرایش و حذف ندارد):** فرمی با فیلدهای کاربر، مقدار (مثبت یا
  منفی) و دلیل. از `CreditService.grant` می‌گذرد و ردیف `grant` با `note`
  می‌سازد. کسر بیشتر از موجودی رد می‌شود. مثل اعطای دستی اشتراک در لاگ ممیزی
  ثبت می‌شود.
- **`PaymentView`:** ستون `credit_pack_id` هم نمایش داده می‌شود.

---

## ۵. فرانت وب (`front/curve`)

- **`billingApi.ts`:** تایپ‌های `CreditPack` و `BillingMe.credits.balance`،
  `FeatureState.credit_price`، و `credit_packs` در پاسخ `getPlans`. متد
  `checkoutPack(packId)` اضافه می‌شود.
- **`PlansPage`:** دو بخش «اشتراک ماهانه» و «خرید بامبو»، به‌اضافهٔ موجودی
  فعلی بامبو.
- **`Paywall` / `UpgradeSheet` هنگام ۴۰۲:** اگر `details.credit_price` عدد
  باشد، متن «این کار X بامبو است؛ موجودی شما Y بامبو» و بسته‌های بامبو کنار
  پلن‌ها نمایش داده می‌شوند.
- **`usePlanPurchase`:** روی وب، بسته با redirect خریده می‌شود. داخل اپ، مثل
  پلن دو مرحله‌ای است، و «اعمال شد» با بیشتر شدن `credits.balance` نسبت به لحظهٔ
  شروع خرید تشخیص داده می‌شود (`bambooArrived`).
- **`CallbackPage`:** پیام «X بامبو به حساب شما اضافه شد».
- **`featureUsageLine`:** برای ویژگی قفل با قیمت: «{label}: با {price} بامبو».
- **آیکون بامبو:** یک asset جدا. سکهٔ پاندا فقط برای XP می‌ماند.
- **`scripts/api-mapping-check.ts`:** با فیلدهای جدید به‌روز می‌شود.

### متن‌های فارسی

| موقعیت | متن |
|---|---|
| ۴۰۲، سهمیه تمام و قیمت دارد | «سهمیهٔ امروزِ «{label}» تمام شد. با {price} بامبو ادامه بده یا اشتراک بگیر.» |
| ۴۰۲، قفل و قیمت دارد | ««{label}» در پلن رایگان نیست. با {price} بامبو استفاده کن یا اشتراک بگیر.» |
| ۴۰۲، قیمت ندارد | همان متن فعلی |

---

## ۶. خطاها

- **بامبوی کافی نیست:** ۴۰۲ (بخش ۲).
- **کار بعد از کسر بامبو شکست می‌خورد:** بازگشت با `ref`. خطا در خودِ بازگشت
  فقط لاگ می‌شود و کار شکست‌خورده را crash نمی‌کند؛ همان الگوی فعلی.
- **callback یا verify تکراری:** `uq_credit_ledger_payment` و قفل `FOR UPDATE`
  روی `Payment` اجازهٔ اعتبار دوباره نمی‌دهند.
- **پرداخت `pending`:** وقتی فروشگاه یا درگاه جواب نمی‌دهد، بامبویی داده
  نمی‌شود و تلاش بعدی دوباره بررسی می‌کند.
- **بسته‌ای که بعد از checkout بایگانی شده:** پرداخت در جریان کامل می‌شود و
  بامبو بر اساس snapshot داده می‌شود.

---

## ۷. تست (pytest روی SQLite، به سبک `backend/tests/test_billing_*.py`)

- **دفتر و موجودی:**
  - کسر اتمیک.
  - کسر بیش از موجودی رد می‌شود و هیچ ردیفی نمی‌سازد.
  - `balance == SUM(delta)` بعد از هر سناریو.
- **ترتیب مصرف:**
  - با اشتراک فعال، بامبو هیچ‌وقت کم نمی‌شود، حتی وقتی سهمیهٔ اشتراک تمام شده.
  - بدون اشتراک، اول سهمیهٔ رایگان و بعد بامبو.
  - ویژگی قفل‌شده با قیمت باز می‌شود و بدون قیمت قفل می‌ماند.
  - ۴۰۲ فیلدهای `credit_price` و `credit_balance` را دارد.
- **بازگشت:**
  - `ref`ِ شارژشده با بامبو، بامبو را برمی‌گرداند.
  - `ref`ِ شارژشده با سهمیه، سهمیهٔ همان روز را برمی‌گرداند.
  - بازگشت دوباره بی‌اثر است.
  - هر سه call site: استریم پاندرابات، `accept-roadmap` و worker.
- **خرید:**
  - زرین‌پال: بسته بامبو اضافه می‌کند و callback تکراری بی‌اثر است. مبلغ
    نادرست رد می‌شود.
  - مایکت: SKU `bamboo_*` پذیرفته و توکن تکراری بی‌اثر است. توکن کاربر دیگر
    ۴۰۹ می‌گیرد.
  - بازار: در فاز ۳، با پاسخ‌های مستند و `http_get` تزریقی.
- **مهاجرت:** `plan_id` روی جدول قدیمی nullable می‌شود و داده‌ها حفظ می‌شوند.
  اجرای دوباره بی‌اثر است.
- **پنل ادمین:**
  - کلید ویژگی نامعتبر رد می‌شود.
  - SKU بدون `bamboo_` رد می‌شود.
  - اعطای دستی، ردیف `grant` و لاگ ممیزی می‌سازد.
- **default-deny:** مسیرهای جدید یا در `ROUTE_GATING` هستند یا در لیست معاف.
- **فرانت:** `api-mapping-check.ts`.

---

## آنچه عمداً ساخته نمی‌شود

- انقضای بامبو.
- مصرف بامبو در حین اشتراک.
- قیمت‌گذاری بر اساس توکن LLM.
- نمایش بامبو در هدر.
- تخفیف یا کد هدیهٔ بامبو.
- بازگشت وجه بستهٔ خریده‌شده؛ فقط اعطا یا کسر دستی در پنل.
- انتقال بامبو بین کاربران.
