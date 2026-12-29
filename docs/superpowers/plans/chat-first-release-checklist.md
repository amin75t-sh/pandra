# چک‌لیست آمادگی انتشار — فعال‌سازی گفتگو-محور (Chat-First Activation)

- **شناسهٔ نسخهٔ پیشنهادی:** `chat-first-activation-2026-12-29`
- **شاخه:** `develop`
- **نقطهٔ بازگشت (Base / Rollback Commit):** `320620f` (`fix(primary): block chit-chat and gibberish from roadmap suggestions`)
- **وضعیت انتشار:** منتشر **نشده** (صرفاً آمادهٔ بررسی و آزمون روی محیط آزمایشی / دستگاه واقعی). هیچ deploy، پیامک واقعی، پرداخت واقعی، یا تغییر پرچم/دادهٔ پروداکشن انجام نشده است.

## وضعیت ۱۸ تسک

| # | عنوان | وضعیت | کامیت |
|---|---|---|---|
| 01 | دسترسی پایه‌ها و ثبت علاقه (`grade_choices`, `grade-interest`) | تکمیل‌شده | `4190d9f` |
| 02 | رویدادهای بازدید مهمان و انتساب یک‌طرفه (`analytics/visits*`) | تکمیل‌شده | `1567db1` |
| 03 | رسیدهای تکرارناپذیر ارسال و رزرو/بازپرداخت (`tutor_turns`) | تکمیل‌شده | `9761e17` |
| 04 | بخش‌بندی موضوعی گفتگو و تغییر دستی درس (`subject_revision`) | تکمیل‌شده | `742e6f1` |
| 05 | مسیریابی درس با Jev و بازگشت به انتخاب دستی | تکمیل‌شده | `6642f55` |
| 06 | خوانش خنثی تصویر و تفکیک سؤال‌های چنددرسی | تکمیل‌شده | `e679cbe` |
| 07 | قرارداد پاسخ آموزشی `TeachingV1` | تکمیل‌شده | `7d73afc` |
| 08 | تولید پاسخ کاملاً مبتنی بر کتاب (حذف fallback بدون شاهد) | تکمیل‌شده | `c8b3360` |
| 09 | مسیرهای `POST/GET /api/app/tutor/turns` و SSE تأییدشده | تکمیل‌شده | `093527b` |
| 10 | قصد ارسال مهمان (`EntryIntent` و پیش‌نویس در حافظه) | تکمیل‌شده | `fe0751e` |
| 11 | شیت ورود/کد/پروفایل و کاتالوگ ۱۲ پایه (`AuthSheet`) | تکمیل‌شده | `7534258` |
| 12 | ناوبری خانهٔ گفتگو-محور و حفظ حریم مهمان | تکمیل‌شده | `5905a33` |
| 13 | کلاینت تکرارناپذیر نوبت و بازیابی قطع شبکه (`turnController`) | تکمیل‌شده | `5d77dfc` |
| 14 | رابط کارت‌های آموزشی `TeachingCards` و گارد منبع | تکمیل‌شده | `ed9ce4e` |
| 15 | ردیابی بازدید، کانال، و شاهد `first_step_seen` | تکمیل‌شده | `f433991` |
| 16 | گزارش عددی مسیر ورود (`entry_report.py`) | **رد‌شده طبق درخواست کاربر** | — |
| 17 | داشبورد ادمین مسیر ورود (`/api/entry-report`) | **رد‌شده طبق درخواست کاربر** | — |
| 18 | آزمون یکپارچه، ساخت، تست مرورگر و چک‌لیست انتشار | تکمیل‌شده | کامیت همین فایل (`test(chat-first): 18 release check`) |

> **یادداشت دربارهٔ تسک‌های ۱۶ و ۱۷:** طبق دستور صریح کاربر («تسک های داشبورد ادمین رو ول کن من داشبورد رو باز نمی کنم»)، پیاده‌سازی گزارش و داشبورد ادمین حذف شد، تغییر نیمه‌تمام `backend/app/admin/activation_panel.py` برگردانده شد و فایل `backend/app/admin/activation_dashboard.py` پاک شد. بخش `/activation` در `front/curve/scripts/chat-first-smoke.cjs` نیز حذف شد تا هیچ ارجاعی به مسیر پیاده‌سازی‌نشده باقی نماند.

## قراردادهای تغییریافته / اضافه‌شده

- **احراز هویت و پایه:**
  - `GET /api/auth/capabilities` — افزودن فیلد `grades` (۱۲ پایه با `state`: `available | interest | retry` و `requires_field`).
  - `POST /api/auth/grade-interest` — ثبت تکرارناپذیر علاقه بدون تغییر پروفایل، اعتبار یا پیامک.
  - `POST /api/auth/verify-otp` — پذیرش `visit_token` اختیاری برای پیوند یک‌طرفهٔ بازدید مهمان.
- **سنجش ورود مهمان و شاهد نمایش:**
  - `POST /api/app/analytics/visits`، `POST /api/app/analytics/visits/events` (اعتبارسنجی سختگیرانه با `422` برای فیلد/مقدار اضافی)، `POST /api/app/analytics/visits/bind`.
  - `POST /api/app/analytics/events` — پشتیبانی از `first_step_seen` با dedupe یکتا بر اساس `(user, message_id)`.
- **ارسال گفتگو-محور و هویت درس:**
  - `POST /api/app/tutor/turns` (پاسخ JSON، یا SSE تأییدشده برای متن پس از اعتبارسنجی منبع) و `GET /api/app/tutor/turns/{request_id}`.
  - `PATCH /api/app/tutor/sessions/{session_id}/subject` با کنترل هم‌زمانی `expected_revision`.
  - حفظ کامل مسیرهای قدیمی `/api/app/tutor/sessions/{session_id}/messages` و `confirm-reading` / `skip-reading`.
- **داده و مهاجرت (`init_db()`):**
  - جداول جدید افزایشی: `grade_interests`, `analytics_visits`, `analytics_visit_events`, `analytics_account_attributions`, `tutor_turns`.
  - ستون‌های افزایشی nullable: `tutor_sessions.subject_revision`, `tutor_messages.subject_at_send`, `tutor_messages.teaching`.
  - بازگشت روی کپی پایگاه قدیمی بدون از دست رفتن دادهٔ قبلی آزموده شد.

## کنترل بامبو و صورت‌حساب

- هیچ مقدار ثابت هدیه یا سقف بامبو در UI یا مهاجرت‌ها هاردکد نشده است؛ مبالغ و موجودی از API و جدول تعرفه خوانده می‌شوند.
- `test_free_credit_policy.py` و `test_billing_route_coverage.py` و `test_chat_release.py` همگی سبز هستند.
- چرخهٔ اعتبار روی `POST /api/app/tutor/turns`:
  - حالت `needs_subject` / `mismatch` هیچ کسر نهایی ندارد و OCR را برای ادامه روی همان `request_id` کش می‌کند.
  - بازپخش همان `request_id` پس از قطع شبکه دقیقاً همان `ai.id` را بدون کسر دوم برمی‌گرداند (`(saved_solution_cards, billed_turns, display_witnesses) == (2, 1, 1)`).
  - اصلاح متنی پس از حل با تعرفهٔ پیام متنی (`tutor.message`) محاسبه می‌شود و OCR دوم اجرا نمی‌کند.
  - در موجودی صفر خطای `402` برمی‌گردد.

## نتایج آزمون‌ها

### بک‌اند و AI (`DATABASE_URL=sqlite:///:memory: ADMIN_PANEL_ENABLED=false`)
- **آزمون هدفمند انتشار و بازگشت:**
  `test_chat_release.py`, `test_billing_route_coverage.py`, `test_primary_access.py`, `test_free_credit_policy.py`, `test_activation_api.py`, `test_admin_panel.py`
  -> **78 passed, 0 failed** (8.78s).
  - `test_upgrade_retry_and_legacy_history`: عبور کامل (بازدید مهمان → OTP اشتباه/صحیح → علاقهٔ پایه → مسدود بودن پروفایل ناقص → عکس چنددرسی با `needs_subject` و انتخاب دستی بدون OCR دوم → ۲ کارت حل‌شده، ۱ کسر، ۱ شاهد نمایش → بازپخش پس از قطع شبکه → اصلاح متنی → ۴۰۲ → خوانایی تاریخچهٔ قدیمی و تأیید خوانش معلق قدیمی → عدم نشت بین دو حساب).
  - `test_migration_idempotent_and_rollback_on_copy`: عبور کامل (اجرای دوبار `init_db()` روی کپی SQLite قدیمی + تمرین rollback روی نسخهٔ پشتیبان).
- **کل مجموعهٔ `backend/tests`** (با نادیده گرفتن فایل نامرتبط `test_dey_exam_offers.py`):
  -> **2082 passed, 31 failed**.
  - تمامی ۳۱ شکست در فایل‌های دست‌نخورده و از پیش موجود رخ داده‌اند (هیچ‌کدام در فایل‌های تغییریافتهٔ این برنامه نیستند):
    - ۳ شکست پایهٔ شناخته‌شده در `test_tutor_rag.py`
    - ۱۲ شکست مربوط به تغییرات قبلی کاتالوگ/مسیریاب (`test_intent_router.py`, `test_multibook.py`, `test_subject_router.py`, `test_roadmap_coverage.py` — مثال: انتظار ۸ کتاب در برابر ۸۳ کتاب و تغییر نام `router_unknown_intent_fallback` به `planner_unknown_intent_fallback`)
    - ۱۶ شکست به علت نبود ردیف پلن رایگان پیش‌فرض در اجرای مشترک `sqlite:///:memory:` (`billing: no free plan row` در `test_adaptive_security.py`, `test_roadmap_auth.py`, `test_tutor.py`, `test_tutor_roadmap_suggestion.py`).
- **مجموعهٔ `ai/tests`:**
  - `pytest --ignore=ai/tests/test_pipeline.py ai/tests`: **222 passed, 2 failed** (هر دو از پیش موجود در `ai/tests/test_normalize_roadmap.py`؛ فایل‌های `ai/rag/query_normalizer.py` و تست آن در این کار تغییر نکرده‌اند).
  - اسکریپت مستقل `ai/tests/test_pipeline.py`: **26 passed, 0 failed**.

### فرانت‌اند (`front/curve`)
- `npm run test:unit`: **82/82 passed**
- `npm run test:api`: **102 assertions passed**
- `npm run test:rtl`: **passed**
- `npm run test:responsive`: **passed**
- `npm run test:theme`: **passed**
- `npm run lint`: **0 errors** (37 warnings از پیش موجود)
- `npm run build` (`tsc -b && vite build`): **passed** (`dist/sw.js` تولید شد؛ 148 entry در precache، 899ms)
- `npm run test:chat-entry` (Playwright روی Vite محلی و مسیرهای mock): **PASS** (`guest, OTP, grades, photo, cards, revisions, retries, history, 402, 401, account change`)

## شواهد تصویری (شبیه‌سازی Playwright)

مسیر پوشه: `/Users/amin/.gemini/antigravity/brain/b24e57b8-8173-4dfb-b52e-9d708c549f1f/chat-first-shots/`

- خانهٔ مهمان: `guest.png` (390px)، `guest-small.png` (360px) — RTL تمیز، بدون سرریز افقی، بدون نمایش دادهٔ خصوصی یا نوار موجودی.
- پنجرهٔ ورود و OTP: `phone.png`، `otp.png` — پیام «عکست آماده‌ست» و نمایش پاک فیلدها.
- تکمیل پروفایل و ۱۲ پایه: `profile.png` — تمام ۱۲ پایه نمایش داده می‌شوند، پایه‌های غیرفعال با برچسب «به‌زودی».
- پاسخ چندکارتی و فرمول: `answer.png` (390px)، `answer-small.png` (360px) — KaTeX (`2x + 4 - 4 = 10 - 4`) خوانا، کنترل‌های قدم بعدی/راه‌حل کامل/منبع.
- مغایرت درس: `mismatch.png` — شیت «درس رو عوض کنیم؟» با بازگشت امن به سؤال.
- عضو بازگشتی و آزمون‌ها: `member.png` (390px)، `member-small.png` (360px)، `exams.png`.

## محدودیت‌های محیط

- در محیط sandbox، اجرای `vite-plugin-pwa` هنگام build به `EPERM` روی `/Users/amin/package.json` می‌خورد و Playwright هنگام باز کردن `127.0.0.1:5191` به `ERR_ACCESS_DENIED` می‌خورد؛ هر دو به‌صورت تک‌دستور مجزا خارج از sandbox اجرا و تأیید شدند.
- `git` سیستم از مسیر `/Library/Developer/CommandLineTools/usr/bin/git` و Python از `/Users/amin/.pyenv/versions/3.11.9/bin/python` استفاده شد.
- فایل‌های نامرتبط `backend/scripts/dey_exam_offers.py` و `backend/tests/test_dey_exam_offers.py` کاملاً دست‌نخورده و خارج از commit باقی ماندند.

## آزموده نشده (نیازمند دستگاه یا محیط آزمایشی واقعی)

- اجرای واقعی روی **میزبان مایکت و بازار (TWA / WebView)** و تشخیص صحیح کانال از روی دستگاه واقعی.
- **ارسال و دریافت پیامک OTP واقعی** (در تست‌ها از `dev_log` استفاده شد).
- **درگاه پرداخت واقعی** برای خرید بامبو.
- **بازگشت دوربین و گالری واقعی** روی Android/iOS و بازگشت از پس‌زمینه.
- **صفحه‌کلید باز واقعی موبایل** و رفتار `visualViewport` روی گوشی فیزیکی.
- **به‌روزرسانی service worker** روی پروداکشن و حفظ نشست بین نسخه‌ها.
- **تأیید دسترسی مستقیم (deep link) و لینک‌های قدیمی** روی دامنهٔ واقعی.

## دستورالعمل بازگشت (Rollback)

1. پیش از انتشار نسخه، از پایگاه داده نسخهٔ پشتیبان کامل بگیرید (در SQLite/PostgreSQL).
2. در صورت نیاز به بازگشت کد:
   - کانتینر/بیلد را به کامیت `320620f` برگردانید.
   - تمام ستون‌ها و جداول اضافه‌شده افزایشی و nullable هستند؛ بنابراین حتی بدون حذف آن‌ها، کد `320620f` بدون خطا با پایگاه داده کار می‌کند.
   - در صورت نیاز به بازگشت کامل اسکیما، نسخهٔ پشتیبان پیش از مهاجرت را بازیابی کنید.
