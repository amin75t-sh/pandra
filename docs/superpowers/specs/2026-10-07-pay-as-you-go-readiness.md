# آمادگی سیستم برای پرداخت به‌ازای مصرف (Pay-as-you-go)

تاریخ: ۲۰۲۶-۱۰-۰۷ — پایه: `develop` @ 32cf69d

## خلاصه

**هیچ کدی برای pay-as-you-go وجود ندارد** و در هیچ spec یا plan‌ای هم طراحی نشده است.
سیستم فعلی فقط اشتراکی است: پلن ← اشتراک با `limits_snapshot` ← سهمیهٔ روزانه/ماهانه.
«سکه»هایی که در فرانت دیده می‌شوند فقط برچسب نمایشی XP هستند
(`docs/superpowers/plans/2026-09-17-daily-challenge.md`: «no new currency, balance, or ledger»).

اما زیرساختِ «گرفتن پول» و «اندازه‌گیری مصرف» آماده است؛ لایهٔ خودِ PAYG
(موجودی، دفتر کل، قیمت هر واحد، کسر/بازگشت از موجودی) باید ساخته شود.
تخمین: حدود **۴۰٪** راه آماده است.

## آنچه آماده است و قابل استفادهٔ مجدد

| بخش | کجا | وضعیت |
|---|---|---|
| ثبت پرداخت + idempotency | `models/billing.py` → `Payment` (`purchase_token_hash` یکتا، `uq_payment_gateway_ref`) | آماده |
| درگاه‌ها | `services/billing/gateways.py`: Zarinpal (redirect)، Bazaar، Myket | Zarinpal آماده؛ واحد مبلغ و فیلدهای پاسخ هنوز «UNVERIFIED»؛ Myket در prod هنوز 404 |
| محصول consumable در Myket | `MyketGateway` — همین الان consumable است | نزدیک‌ترین چیز به «بستهٔ اعتبار» |
| نقاط اندازه‌گیری مصرف | `EntitlementService.consume/refund` در حدود ۱۵ محل (tutor، roadmaps، adaptive) — بعد از موفق شدنِ کار شارژ می‌شود | آماده |
| رجیستری بستهٔ ویژگی‌ها | `services/billing/features.py` → `FEATURE_KEYS` | آماده (واحدِ طبیعیِ قیمت‌گذاری) |
| default-deny | `ROUTE_GATING` + `test_billing_route_coverage.py` | آماده — هیچ مسیر گرانی بی‌صدا رایگان نمی‌ماند |
| ۴۰۲ ساختاریافته + شیت ارتقا در فرانت | `errors.plan_required/quota_exceeded`، `Paywall.tsx`، `UpgradeSheet.tsx` | آماده، ولی فقط «پلن را ارتقا بده» می‌گوید |
| پنل ادمین | `admin/views.py` → «اشتراک و پرداخت» | آماده برای افزودن view جدید |

## آنچه کم است

1. **دفتر کل اعتبار (ledger)**
   - جدول جدید لازم است. Alembic نداریم، پس ستون موجودی روی `users` نمی‌شود گذاشت
     (`_sync_missing_columns` فقط ستون nullable اضافه می‌کند).
   - کسر باید اتمیک باشد، مثل `UPDATE … SET balance = balance - :cost WHERE balance >= :cost`.
   - الگوی فعلی سهمیهٔ ماهانه (SUM و سپس بازخوانی) برای پول قابل قبول نیست. خودِ کد اعتراف می‌کند که دقیق نیست.
2. **بازگشت به همان منبعِ شارژشده** (سخت‌ترین بخش)
   - همهٔ `consume`/`refund`ها و refundهای worker (`workers/adaptive_jobs.py`، که با `day` برمی‌گرداند) فرض می‌کنند فقط یک منبع وجود دارد: شمارندهٔ سهمیه.
   - با دو منبع (سهمیهٔ پلن + اعتبار)، هر شارژ باید یک «رسید» (charge id) برگرداند تا refund به منبع درست برگردد.
3. **محل تعریف بستهٔ اعتبار**
   - `Payment.plan_id` و `BillingService.activate()` همیشه یک `Subscription` می‌سازند.
   - راه اول: ستون nullable `kind` روی `Plan`. راه دوم: جدول جداگانهٔ `credit_packs`.
   - در هر دو حالت `activate` یک شاخهٔ «اعطای اعتبار» لازم دارد.
4. **Bazaar consumable**
   - آداپتر فعلی بازار برای اشتراک طراحی شده (`valid_until`، `auto_renewing`).
   - اپ اندروید (`app/pandra_bot`، شاخهٔ `main`) هم فقط جریان اشتراک دارد (`SubscriptionVerifier`).
5. **قیمت هر ویژگی**
   - باید در پنل ادمین قابل ویرایش باشد و در برابر `FEATURE_KEYS` اعتبارسنجی شود.
6. **API و فرانت**
   - `GET /billing/me` و payload خطای ۴۰۲ باید موجودی و هزینهٔ این عمل را برگردانند.
   - فایل‌هایی که باید تغییر کنند: `billingApi.ts`، `Paywall.tsx`، `UpgradeSheet.tsx`، `PlansPage.tsx`، `scripts/api-mapping-check.ts`.
7. **هزینهٔ واقعی LLM**
   - مصرف توکن ثبت نمی‌شود. فقط یک خط لاگ در `ai/rag/clients.py` هست.
   - اگر قیمت‌گذاری بر اساس توکن باشد، این بخش از صفر ساخته می‌شود.

## تصمیم‌های باز (قبل از هر کدی)

1. **واحد شارژ:**
   - «اعتبار به‌ازای هر استفاده از ویژگی» (روی همان `FEATURE_KEYS`؛ پیشنهادی، چون نقاط اندازه‌گیری آماده است)، یا
   - «ریال به‌ازای توکن LLM» (اندازه‌گیری هزینه از صفر).
2. **رابطه با اشتراک:**
   - اعتبار فقط بعد از تمام شدن سهمیهٔ پلن مصرف شود (overage)، یا
   - جایگزین اشتراک شود؟
3. **کانال فروش بستهٔ اعتبار:** Zarinpal (وب)، Myket، Bazaar — کدام‌ها؟
4. **انقضای اعتبار:** اعتبار خریده‌شده منقضی می‌شود یا نه؟
