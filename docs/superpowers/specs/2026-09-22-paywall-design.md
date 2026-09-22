# طراحی paywall: پلن‌های ماژولار، سهمیهٔ مصرف و پرداخت

تاریخ: ۲۰۲۶-۰۹-۲۲

## هدف

محصول امروز هیچ paywall ندارد: هر کاربرِ احراز‌هویت‌شده به همه‌چیز دسترسی کامل
دارد و هیچ سقفی روی فراخوانی‌های LLM نیست. این طراحی سه چیز اضافه می‌کند:

۱. **Entitlement** — چه قابلیتی برای چه کسی باز است.
۲. **سهمیهٔ مصرف** — چند بار، در چه پنجرهٔ زمانی.
۳. **پرداخت** — چطور کاربر از رایگان به پولی می‌رود.

با این قید که پلن‌ها **داده‌اند نه کد**: مدیر محصول از پنل ادمین پلن می‌سازد،
سقف‌ها را عوض می‌کند و قیمت می‌گذارد، بدون دیپلوی.

## وضعیت فعلی

- بک‌اند زنده `backend/` (FastAPI) است. `server/` (Flask) مرده است — یک کامیت
  دارد و در هیچ `docker-compose` یا `deploy/` ارجاع نشده. پس **یک نقطهٔ
  enforcement** داریم.
- `backend/app/errors.py` یک `APIError` با `{code, message, details}` دارد و
  `rate_limited()` موجود فقط ۴۲۹ خودِ LLM را پاس می‌دهد — ربطی به سهمیه ندارد.
- پروژه Alembic ندارد. `init_db()` با `create_all()` جدول تازه را کامل می‌سازد،
  ولی `_sync_missing_columns` فقط ستون **nullable** به جدول موجود اضافه می‌کند.
- پنل ادمین (`backend/app/admin/`) با `starlette-admin` ساخته شده، پشت فلگ
  `ADMIN_PANEL_*` و fail-closed.
- هنوز کاربر واقعی در پرود نداریم، پس مهاجرت کاربران موجود موضوعیت ندارد.

## تصمیم‌های محصولی (ورودی این طراحی)

- پلن رایگان فقط **چت تیوتر** و **ساخت رودمپ** را دارد، هر دو با سقف. درس و
  کوییزِ گره‌های رودمپ هم در رایگان باز است ولی سقف جداگانه دارد.
- خواندن تصویر، یادگیری تطبیقی و چالش روزانه در رایگان **قفل کامل**اند.
- پلن‌های پولی هم سقف دارند، فقط بالاتر.
- ساختار پلن‌ها ماژولار و از پنل ادمین ساخته می‌شود.
- سقف‌ها هم **روزانه** و هم **ماهانه**.
- درگاه‌ها: زرین‌پال (وب)، بازار و مایکت (پرداخت درون‌برنامه‌ای اندروید).
  پوستهٔ اندروید هنوز ساخته نشده، پس این دور فقط موک + زرین‌پال ساخته می‌شود.

---

## ۱. مدل داده

چهار جدول **جدید**؛ هیچ ستون تازه‌ای روی `users`. این عمدی است: `create_all()`
جدول نو را کامل می‌سازد، در حالی که افزودن ستون به جدول زندهٔ `users` به محدودیت
nullable-only برمی‌خورد.

### `plans`

| ستون | نوع | توضیح |
|---|---|---|
| `id` | String(36) | uuid4 |
| `key` | String(40), unique | مثل `free`، `pro-1m` |
| `title_fa` | String(80) | نامی که به کاربر نشان داده می‌شود |
| `is_free` | bool | دقیقاً یک ردیف true است |
| `is_archived` | bool | از لیست خرید خارج، اشتراک‌های موجود دست‌نخورده |
| `price_rials` | int | برای بازار/مایکت فقط نمایشی — ادامه را ببینید |
| `duration_days` | int | طول اشتراک |
| `sort_order` | int | ترتیب نمایش |
| `limits` | JSON | قلب ماجرا، پایین |
| `gateway_skus` | JSON | `{"bazaar": "...", "myket": "..."}` |
| `created_at` / `updated_at` | DateTime | |

شکل `limits`:

```json
{"tutor.message":    {"daily": 10, "monthly": 150},
 "roadmap.generate": {"daily": 1,  "monthly": 10},
 "roadmap.node":     {"daily": 3,  "monthly": 30}}
```

سه قاعده، بدون استثنا:

- **کلید در `limits` نباشد ⇒ قفل کامل** (خطای `PLAN_REQUIRED`).
- **عدد ⇒ سقف آن پنجره.**
- **`null` ⇒ بی‌نهایت.**

مجموعهٔ کلیدهای مجاز یک رجیستری بستهٔ کد است (بخش ۲)؛ ادمین کلید اختراع نمی‌کند
ولی اعداد و اینکه کدام کلید در کدام پلن باشد کاملاً دادهٔ اوست.

`init_db()` ردیف `free` را به‌شکل idempotent می‌کارد (بر اساس `key`, فقط اگر
نبود). یعنی تنظیم سقف رایگان هم از همان پنل انجام می‌شود، نه از کد.

### `subscriptions`

`id` · `user_id` (index) · `plan_id` (FK) · `status` (`active`/`expired`) ·
`starts_at` · `ends_at` · `source` (`payment`/`admin_grant`) ·
`plan_key_snapshot` · `price_rials_snapshot` · `limits_snapshot` (JSON) ·
`created_at`

**اسنپ‌شات الزامی است.** entitlement از `limits_snapshot` خوانده می‌شود نه از
ردیف زندهٔ `plans`. اگر فردا سقف `pro-1m` در پنل عوض شود، سقفِ کسی که دیروز
خریده عقب‌گرد نمی‌کند. این همچنین دلیلی است که آرشیو کردن پلن، مشترکان فعلی را
یتیم نمی‌کند.

یک کاربر حداکثر یک اشتراک `active` دارد (تضمین در سرویس، نه constraint دیتابیسی،
چون شرطی است).

### `payments`

`id` · `user_id` · `plan_id` · `amount_rials` (اسنپ‌شات) · `gateway`
(`mock`/`zarinpal`/`bazaar`/`myket`) · `gateway_ref` (nullable تا وقتی `start` برنگشته) · `channel`
(`web`/`bazaar`/`myket`) · `status` (`pending`/`paid`/`failed`) ·
`subscription_id` (nullable) · `raw` (JSON) · `created_at` · `verified_at`

`UniqueConstraint(gateway, gateway_ref)` — callback درگاه به‌طور معمول دوبار
می‌خورد (رفرش کاربر، retry خودِ PSP) و رسید فروشگاه هم قابل ارسال دوباره است.

### `usage_counters`

کلید مرکب `(user_id, feature_key, day)` · `count` (int)

**فقط یک واحد: روز.** سقف ماهانه با `SUM` روی ردیف‌های آن ماه درمی‌آید — نه جدول
دوم، نه job پاک‌کننده، و ریست خودبه‌خود از عوض‌شدن تاریخ می‌آید.

`day` از **`Asia/Tehran`** حساب می‌شود، نه از `datetime.now(timezone.utc)` که
بقیهٔ مدل‌ها استفاده می‌کنند. اگر از UTC بیاید، سهمیهٔ کاربر ساعت ۳:۳۰ بامداد
ریست می‌شود.

پنجرهٔ ماهانه = **ماه شمسی تقویمی، برای رایگان و پولی یکسان**. یک قاعده به‌جای
دو تا، و چون جدول بر مبنای روز است این تصمیم فقط در کوئری زندگی می‌کند؛ عوض
کردنش بعداً مهاجرت داده نمی‌خواهد. هزینه‌اش این است که خریدِ اواخر ماه، سهمیهٔ
ماهانه‌اش زود تازه می‌شود؛ سقف روزانه جلوی سوءاستفادهٔ معنادار را می‌گیرد.

---

## ۲. دروازه و نقاط کسر

### رجیستری بستهٔ قابلیت‌ها

| کلید | چه چیزی را می‌سنجد |
|---|---|
| `tutor.message` | یک پیام متنی کاربر در چت |
| `tutor.image_read` | یک بار خواندن تصویر |
| `roadmap.generate` | یک ساخت یا بازسازی رودمپ |
| `roadmap.node` | باز کردن درس یا کوییز یا جزئیاتِ یک گره |
| `adaptive.generate` | یک job تولید رودمپ یا درسِ تطبیقی |
| `daily_challenge` | دسترسی به چالش روزانه (فقط چک دسترسی، بدون شمارش) |

### Default-deny

یک نگاشت `(method, path_template) → feature_key` به‌علاوهٔ یک **لیست صریح
معافیت**، و یک تست که روی `app.routes` راه می‌رود و ادعا می‌کند هر مسیر یا
نگاشت‌شده است یا معاف. روت گرانِ بعدی که کسی اضافه کند و یادش برود، تست را قرمز
می‌کند. بدون این محافظ، «پلن ماژولار» ظرف چند ماه می‌پوسد چون هر روت تازه بی‌صدا
رایگان می‌ماند.

نگاشت کاملِ مسیر↔کلید در پیوست «الف» آمده است؛ آنچه اینجا می‌آید دلیل
معافیت‌هاست:

- `auth`, `catalog`, `account/settings`, `progress` — خواندنی و ارزان.
- `internal_router` چالش روزانه (`POST /internal/daily-challenge/generate`) —
  وُرکر از `DAILY_CHALLENGE_URL` صدایش می‌زند، کاربر نیست.
- `jobs_router`: `GET /{job_id}` و `GET /{job_id}/events` — سهمیه‌دار کردن poll
  یعنی job در حال اجرا وسط کار می‌میرد.
- همهٔ `GET`‌های درس و کوییز (`roadmaps/.../lesson`, `.../quiz`,
  `adaptive/.../lesson/current`, `.../roadmap/preview|active`) — دوباره خواندنِ
  چیزی که قبلاً تولید و پرداخت شده نباید دوباره پول بگیرد.

### ۴۰۲، نه ۴۲۹

`isRetryable()` در `front/curve/src/shared/api/client.ts` برای ۴۲۹ مقدار
`retryable: true` می‌دهد و `apiRetry` روی آن دوباره تلاش می‌کند. اگر اتمام سهمیه
را ۴۲۹ بفرستیم، سه بار hammer می‌شود و به کاربر «دوباره تلاش کن» نشان می‌دهد
برای دیواری که تا فردا تکان نمی‌خورد — و از ۴۲۹ واقعیِ LLM (همان `_RATE_LIMIT_MSG`
در `tutor.py` و `roadmaps.py`) قابل تفکیک نیست.

پس دو خطای تازه در `errors.py`:

```python
def plan_required(message, details=None):  return APIError(402, "PLAN_REQUIRED", message, details)
def quota_exceeded(message, details=None): return APIError(402, "QUOTA_EXCEEDED", message, details)
```

`details` = `{feature, scope: "daily"|"monthly", limit, used, resets_at}`.
`APIError` از قبل `details` دارد و `api_error_response` آن را بیرون می‌دهد، پس
لایهٔ خطا تغییری نمی‌کند.

### سه الگوی کسر

**همزمان** (چت غیر استریم، گره‌های رودمپ): چک و کسر قبل از فراخوانی سرویس.

**فقط چک، بدون کسر** — دو مورد که شمردنشان غلط می‌شود: `GET /daily-challenge`
همان چالشِ از پیش تولیدشده را برمی‌گرداند، پس هر رفرش کاربر یک واحد می‌خورد بی
آنکه کاری انجام شده باشد؛ و `POST /tutor/uploads` هنوز چیزی نخوانده، پس کاربری
که عکس می‌فرستد و پشیمان می‌شود نباید سهمیه بدهد. هر دو فقط دسترسی را چک می‌کنند
(`PLAN_REQUIRED`) و کسر در نقطهٔ واقعیِ کار انجام می‌شود.

**استریم** (`POST tutor/sessions/{id}/messages/stream` و
`POST roadmaps/generate/stream`): کسر **قبل از ساخته‌شدن `StreamingResponse`** —
در `post_message_stream` یعنی بالای بدنهٔ روت، کنار همان چک `attachment_id`.
بعد از باز شدن استریم نمی‌شود ۴۰۲ تمیز فرستاد. نتیجهٔ جانبی خوبش این است که فرانت
یک ۴۰۲ معمولی با بدنهٔ JSON می‌بیند، نه یک `_sse("error")` که باید جدا فهمیده شود.

**ناهمزمان** (`adaptive.generate`): **رزرو موقع enqueue، بازگرداندن موقع شکست
نهایی**. اگر موقع اتمام بشماریم، کلاینت می‌تواند N تا job همزمان بفرستد و همه
رایگان باشند.

یک تغییر لازم در کد موجود: `GenerationQueue.enqueue()` با `idempotency_key` کار
می‌کند و اگر job قبلی با همان کلید باشد همان را برمی‌گرداند، ولی به صدازننده
نمی‌گوید که تازه ساخته شد یا نه. امضایش به `(job, created: bool)` تغییر می‌کند
(دو صدازننده در `api/routes/adaptive_learning.py`) تا retry کاربر دوبار از سهمیه
کم نکند.

### همزمانی

`consume()` یک UPSERT اتمیک است که `count` جدید را برمی‌گرداند و **بعد** با سقف
مقایسه می‌شود — نه «بخوان، جمع بزن، بنویس». اگر از سقف رد شد، همان تراکنش برگردانده
می‌شود و ۴۰۲ می‌خورد. روی SQLite (توسعه) و PostgreSQL (پرود) هر دو با
`INSERT ... ON CONFLICT DO UPDATE ... RETURNING` کار می‌کند.

---

## ۳. پرداخت: دو خانواده

سه درگاه، دو جنس. زرین‌پال وب است (redirect ← callback ← تأیید سرور-به-سرور).
بازار و مایکت پرداخت درون‌برنامه‌ای اندروید هستند: *کلاینت* خرید را با SDK
فروشگاه انجام می‌دهد، `purchase_token` می‌گیرد، آن را به سرور می‌دهد و سرور با
Developer API فروشگاه اعتبارسنجی می‌کند. هیچ redirect و callbackی وجود ندارد.

### درز، جایی که واقعاً مشترک است

نقطهٔ اشتراک این سه *شروع* پرداخت نیست، *فعال‌سازی* است:

```
Verdict = {status: paid|failed|pending, amount_rials, gateway_ref, raw}
activate(payment, verdict) -> Subscription        # مشترک هر سه
```

و بالای آن دو Protocol:

```python
class RedirectGateway(Protocol):          # zarinpal, mock
    def start(payment, callback_url) -> StartResult   # {gateway_ref, redirect_url}
    def verify(payment, callback_params) -> Verdict

class StoreBillingGateway(Protocol):      # bazaar, myket — این دور ساخته نمی‌شود
    def verify_receipt(payment, purchase_token) -> Verdict
```

خانوادهٔ دوم `start` ندارد و این غیبت عمدی است. اگر `start` را به‌زور در یک
Protocol مشترک نگه داریم، بعداً `NotImplementedError` می‌ماند — که یعنی درز را
اشتباه بریده‌ایم.

### چیزهایی که الان در مدل داده می‌نشینند تا بعداً مهاجرت نخواهد

- `plans.gateway_skus` — محصول در کنسول بازار و مایکت جدا تعریف می‌شود و
  **قیمتش همان‌جا تعیین می‌شود**. برای آن دو، `price_rials` فقط نمایشی است و
  مبلغ معتبر همانی است که فروشگاه در `Verdict.amount_rials` برمی‌گرداند.
- `payments.channel` — و `GET /billing/plans` کانال کلاینت را می‌گیرد و فهرست
  درگاه را بر اساسش فیلتر می‌کند: مرورگر فقط زرین‌پال، نسخهٔ بازار فقط بازار.
  قوانین فروشگاه فروش کالای دیجیتال از مسیر دیگر را ممنوع می‌کنند، پس این فیلتر
  یک الزام است نه تزئین.

### چه چیزی در این دور ساخته می‌شود

`MockGateway` (پیش‌فرض) و `ZarinpalGateway`. انتخاب با
`PAYMENT_GATEWAY: str = "mock"` در `config.py` — همان الگوی `OTP_SENDER = "dev_log"`
که از قبل در پروژه هست. زرین‌پال نوشته می‌شود ولی تا وقتی `ZARINPAL_MERCHANT_ID`
تنظیم نشده خاموش می‌ماند (fail-closed، مثل `mount_admin`).

`MockGateway.start` یک `gateway_ref` تصادفی می‌سازد و `redirect_url` را به یک
صفحهٔ ساختگیِ خودِ اپ می‌دهد با دو دکمه: «پرداخت موفق» و «انصراف». یعنی کل زنجیره
— انتخاب پلن، ردیرکت، بازگشت، تأیید، فعال‌شدن اشتراک، تغییر سقف‌ها، آزاد شدن
قابلیت‌های قفل — بدون درگاه واقعی قابل کلیک و قابل تست است.

### اندپوینت‌ها

| مسیر | کار |
|---|---|
| `GET /api/app/billing/plans?channel=web` | پلن‌های آرشیو‌نشده + درگاه‌های مجاز آن کانال |
| `POST /api/app/billing/checkout` | فقط خانوادهٔ ردیرکتی؛ `Payment` با مبلغ اسنپ‌شات می‌سازد، `redirect_url` می‌دهد |
| `GET /api/app/billing/callback/{gateway}` | بازگشت از درگاه |
| `POST /api/app/billing/receipt` | فقط خانوادهٔ فروشگاهی — **این دور ساخته نمی‌شود**، فقط قراردادش در همین spec ثبت است تا تیم اندروید بداند |
| `GET /api/app/billing/me` | پلن فعلی، انقضا، و مصرف/سقف هر کلید |

`GET /billing/me` همانی است که به فرانت اجازه می‌دهد قفل را *قبل* از خوردن به
۴۰۲ نشان دهد.

### Idempotency — مهم‌ترین قسمت این بخش

- یکتایی روی `(gateway, gateway_ref)`.
- اگر `Payment` قبلاً `paid` است، تأیید دوباره همان `subscription_id` موجود را
  برمی‌گرداند و **ماه دوم اضافه نمی‌کند**.
- پارامترهای کوئریِ callback **هیچ‌وقت سند پرداخت نیستند**؛ فقط برای پیدا کردن
  `Payment` استفاده می‌شوند و بعد `verify` سرور-به-سرور تصمیم می‌گیرد.
- مبلغی که درگاه گزارش می‌کند با `amount_rials` اسنپ‌شات‌شده مقایسه می‌شود؛
  نابرابری یعنی `failed`، نه فعال‌سازی.

همهٔ این‌ها در `MockGateway` هم پیاده می‌شوند، چون تست‌ها همین را تمرین می‌دهند.

### تمدید و ارتقا

خرید روی اشتراک فعال `ends_at` را جلو می‌برد: `max(now, ends_at) + duration_days`.
خرید پلن دیگر، اشتراک قبلی را `expired` می‌کند و اشتراک تازه می‌سازد. بدون
proration و بدون کوپن — خواسته نشده.

---

## ۴. پنل ادمین

یک `DropDown("اشتراک و پرداخت", icon="fa fa-credit-card")` در `build_views()` با
چهار view، هماهنگ با قانونی که `views.py` در بالای خودش نوشته: «view فقط جایی
نوشتنی است که مقدار غلط با تایپ مقدار درست برگردد».

**`PlanView` — کاملاً CRUD.** تنها view نوشتنی و ساختنی پنل. سه محافظ:

- `can_delete → False`، به‌جایش `is_archived`. حذف پلنی که مشترک زنده دارد،
  `plan_id` آن‌ها را یتیم می‌کند. (entitlement از اسنپ‌شات می‌خواند، پس آرشیو
  بی‌خطر است.)
- override روی `validate`: هر کلید `limits` باید در رجیستری شش‌تایی باشد و هر
  مقدار `null` یا عدد نامنفی. کلید تایپی‌شده باید موقع ذخیره خطا بدهد، نه اینکه
  بی‌صدا به «قفل کامل» تبدیل شود.
- ردیف `is_free=True` قابل ویرایش ولی غیرقابل آرشیو — آرشیو شدنش یعنی کاربر
  بدون اشتراک هیچ entitlement‌ای ندارد و کل اپ قفل می‌شود.

**`SubscriptionView` — نوشتنی و ساختنی، محدود.** همان «فعال‌سازی دستی»: ادمین
برای یک کاربر اشتراک می‌سازد با `source="admin_grant"` یا `ends_at` را تمدید
می‌کند. فیلدهای اسنپ‌شات از پلن پر می‌شوند و از `exclude_fields_from_edit`اند.
`can_delete → False`؛ لغو با عوض کردن `status` به `expired` تا رد تاریخی بماند.

**`PaymentView` — فقط خواندنی.** ردیف پرداخت سند مالی است. ستون `raw` (پاسخ خام
درگاه) مثل `code_hash` و `token_hash` از list و detail و **export** بیرون می‌ماند.

**`UsageCounterView` — فقط خواندنی.** برای وقتی کاربری می‌گوید «سهمیه‌ام اشتباه
حساب شده»، با `searchable_fields = ["user_id"]`.

برچسب‌ها از همان `COLUMN_LABELS` مشترک، به‌علاوهٔ چند کلید تازه (`plan_id` →
«پلن»، `ends_at` → «پایان اشتراک»، `feature_key` → «قابلیت»، …).

---

## ۵. فرانت‌اند

### یک نقطهٔ ورود برای ۴۰۲

`client.ts` الان روی ۴۰۱ یک `UNAUTHORIZED_EVENT` شلیک می‌کند و لایهٔ auth یک‌جا
گوش می‌دهد. همان الگو برای ۴۰۲: `PAYMENT_REQUIRED_EVENT` با payload برابر
`err.details`، و یک شنوندهٔ واحد در `providers.tsx` که شیت ارتقا را باز می‌کند.
بدون این، هر صفحه دست‌وپای خودش را برای «سهمیه تمام شد» اختراع می‌کند.

`ApiError` فیلد `details` ندارد؛ اضافه می‌شود و از `err.details` پر می‌شود، تا
`{feature, scope, limit, used, resets_at}` به شیت برسد و پیام دقیق باشد:
«سهمیهٔ امروزِ گفتگو تمام شد» در برابر «سهمیهٔ این ماه تمام شد».

### مسیر دومی که از `apiFetch` رد نمی‌شود

`tutorApi.ts` استریم را با `fetch` + `getReader()` دستی می‌خواند و هیچ‌وقت وارد
شاخهٔ `!res.ok` در `client.ts` نمی‌شود. آنجا هم ۴۰۲ باید قبل از شروع خواندن بدنه
تشخیص داده و همان event شلیک شود.

### سه چیز تازه در UI

- `shared/api/billingApi.ts` کنار بقیهٔ فایل‌های `shared/api/`.
- صفحهٔ پلن‌ها `/app/plans` که از `GET /billing/plans?channel=…` پر می‌شود —
  **هیچ قیمت و سقفی در فرانت hard-code نمی‌شود**، وگرنه «ماژولار از پنل ادمین»
  نصفه می‌ماند. به‌علاوهٔ `/app/plans/callback` برای نمایش نتیجهٔ تأیید.
- یک ردیف در `pages/Profile/components/SettingsList.tsx`: پلن فعلی، تاریخ
  انقضا، مصرف/سقف — از `GET /billing/me`. همین به صفحه‌ها اجازه می‌دهد قفل را
  قبل از ۴۰۲ نشان دهند (مثلاً دکمهٔ «خواندن تصویر» با نشان قفل).

`channel` از یک متغیر build می‌آید: `VITE_APP_CHANNEL`، پیش‌فرض `web`. نسخهٔ
بازار بعداً همان کد با build متفاوت است.

---

## ۶. تست

**بک‌اند**

- مصرف و ریست روزانه به وقت `Asia/Tehran` (شامل مرز نیمه‌شب تهران در UTC).
- سقف ماهانه از `SUM` روی ماه شمسی.
- همزمانی: دو `consume` همزمان روی سقف ۱ ⇒ دقیقاً یکی موفق.
- ۴۰۲ درست روی هر سه الگو: همزمان، استریم (قبل از باز شدن استریم)، ناهمزمان
  (رزرو در enqueue، بازگرداندن در شکست).
- `enqueue` با `idempotency_key` تکراری ⇒ فقط یک بار کسر.
- تأیید دوبارهٔ همان پرداخت ⇒ همان اشتراک، بدون ماه اضافه.
- مبلغ نامساوی در `Verdict` ⇒ `failed`، بدون فعال‌سازی.
- کاربر بدون اشتراک ⇒ سقف‌های ردیف `free`.
- پلن آرشیوشده ⇒ از `GET /plans` بیرون، ولی مشترک فعلی‌اش دست‌نخورده.
- **تست default-deny**: هر مسیر در `app.routes` یا در نگاشت است یا در لیست معافیت.
- `PlanView.validate` کلید ناشناخته در `limits` را رد می‌کند.

**فرانت**

- شیت ارتقا از هر دو مسیر باز می‌شود: `apiFetch` و استریمِ `tutorApi`.
- ۴۲۹ واقعیِ LLM هنوز پیام «دوباره تلاش کن» می‌دهد و با ۴۰۲ قاطی نمی‌شود.

---

## آنچه عمداً ساخته نمی‌شود

کوپن و کد تخفیف، proration، اعتبار معرفی دوست، چند پلن هم‌زمان برای یک کاربر،
بازگشت وجه خودکار، و `POST /billing/receipt` (قراردادش ثبت است، پیاده‌سازی‌اش
وقتی است که پوستهٔ اندروید ساخته شود).

---

## پیوست الف — نگاشت کامل مسیر ↔ کلید

این جدول همان چیزی است که تست default-deny بر اساسش قضاوت می‌کند. هر مسیری که
در `app.routes` باشد و نه اینجا نه در لیست معاف، تست را قرمز می‌کند.

### چت تیوتر (`/api/app/tutor`)

| مسیر | کلید | یادداشت |
|---|---|---|
| `POST /sessions/{id}/messages` (بدون `attachment_id`) | `tutor.message` | |
| `POST /sessions/{id}/messages` (با `attachment_id`) | `tutor.image_read` | یک پیامِ تصویری فقط `image_read` می‌خورد، نه هر دو |
| `POST /sessions/{id}/messages/stream` | `tutor.message` | کسر قبل از `StreamingResponse` |
| `POST /uploads` | `tutor.image_read` — **فقط چک، بدون کسر** | کاربری که عکس آپلود می‌کند و پشیمان می‌شود نباید سهمیه بدهد؛ ولی اگر اصلاً حق خواندن تصویر ندارد، باید همان‌جا ۴۰۲ بگیرد نه بعد از آپلود |
| `POST .../confirm-reading`, `.../skip-reading` | معاف | ادامهٔ خواندنی است که قبلاً پولش داده شده |
| `POST .../accept-roadmap` | `roadmap.generate` | واقعاً رودمپ می‌سازد |
| `POST .../decline-roadmap` | معاف | |
| `GET /subjects`, `GET /sessions`, `GET .../messages`, `POST /sessions`, `DELETE /sessions/{id}`, `GET /attachments/{id}` | معاف | |

### رودمپ (`/api/app/roadmaps`)

| مسیر | کلید |
|---|---|
| `POST /generate`, `POST /generate/stream`, `POST /generate/structure`, `POST /{id}/rebuild` | `roadmap.generate` |
| `POST /{id}/items/{node}/detail`, `POST .../lesson`, `POST .../quiz` | `roadmap.node` |
| `GET .../lesson`, `GET .../quiz`, `GET /{id}`, `GET /` | معاف |
| `POST .../quiz/answer`, `POST .../complete` | معاف — پاسخ دادن و بستن گره چیزی تولید نمی‌کند |
| `POST .../rag-context` | معاف — ابزار دیباگ |
| `GET /debug/*` | معاف |

**قاعدهٔ صریح برای `roadmap.node`:** هر `POST`ی که محتوا تولید می‌کند یک واحد
است. باز کردن یک گره که هم درس و هم کوییزش تازه ساخته شود ۲ واحد می‌خورد.
عدد این کلید در پنل با همین فرض تنظیم می‌شود.

### یادگیری تطبیقی (`/api/app/learning-sessions`)

| مسیر | کلید |
|---|---|
| `POST /{id}/roadmap/generate`, `POST /{id}/nodes/{node}/lesson` | `adaptive.generate` — رزرو در enqueue |
| `POST ""` (ساخت نشست), `POST /{id}/diagnostic/start`, `POST /{id}/diagnostic/submit` | `adaptive.generate` |
| `POST /{id}/adaptation-proposals/generate` | `adaptive.generate` |
| `POST /{id}/diagnostic/skip`, `POST /{id}/roadmap/activate`, `POST /{id}/adaptation-proposals/{pid}/apply` | معاف — تصمیم کاربر روی چیزی که قبلاً تولید شده |
| `POST /{id}/stages/{sid}/attempts`, `POST /{id}/stages/{sid}/complete` | معاف |
| همهٔ `GET`ها + `jobs_router` | معاف |

### چالش روزانه (`/api/app/daily-challenge`)

| مسیر | کلید |
|---|---|
| `GET ""` | `daily_challenge` — **فقط چک، بدون کسر** |
| `POST /{id}/answers` | معاف |
| `POST /internal/daily-challenge/generate` | معاف — وُرکر، نه کاربر |

### بقیه

`auth`, `catalog`, `account` (settings / focus / notifications / achievements /
quiz-results / profile), `progress`, و خودِ `billing` همگی معاف‌اند.
