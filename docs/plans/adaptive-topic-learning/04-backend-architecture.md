# معماری بک‌اند، داده، API و امنیت

وضعیت: تأییدشده  
وابسته به: [موتور درس مرحله‌ای و Grounding](./03-staged-lesson-engine.md)

## مرز ماژول

ماژول `AdaptiveLearning` این مسئولیت‌ها را پشت یک رابط واحد پنهان می‌کند:

- ایجاد و ادامه جلسه یادگیری
- تعیین‌سطح
- ساخت، پیش‌نمایش و فعال‌سازی نقشه
- اجرای درس مرحله‌ای
- ثبت شواهد و محاسبه تسلط
- ساخت و اعمال پیشنهاد اصلاح

کنترلرها مستقیماً با مدل زبانی، RAG یا جدول‌های داخلی کار نمی‌کنند.

## مدل‌های اصلی

| مدل | مسئولیت |
|---|---|
| `LearningSession` | جلسه اصلی دانش‌آموز برای یک مبحث |
| `DiagnosticAttempt` | پاسخ‌ها و نتیجه تعیین‌سطح |
| `RoadmapVersion` | نسخه‌های پیش‌نمایش و فعال نقشه |
| `RoadmapNode` | مرحله، مهارت، زمان و پیش‌نیاز |
| `SkillMastery` | امتیاز و اطمینان تسلط هر مهارت |
| `LessonVersion` | نسخه درس متصل به نقشه و منابع |
| `LessonStage` | بخش‌های مرحله‌ای درس |
| `LearningAttempt` | پاسخ، تعداد تلاش و بازخورد |
| `MasteryEvidence` | شاهدی که تسلط را تغییر داده است |
| `AdaptationProposal` | پیشنهاد اصلاح نقشه |
| `GenerationJob` | وضعیت کارهای طولانی تولید محتوا |

`LearningSession` ریشه جریان و نگه‌دارنده شناسه نسخه فعال نقشه است.

## وضعیت جلسه

`draft → diagnostic → roadmap_generating → roadmap_review → active → assessment → adaptation_review → completed`

وضعیت `action_required` برای خطای قابل‌بازیابی استفاده می‌شود. هیچ شکست تولیدی نباید جلسه را در وضعیت مبهم رها کند.

## API پیشنهادی

```text
POST /api/adaptive-sessions
POST /api/adaptive-sessions/{id}/diagnostic/start
POST /api/adaptive-sessions/{id}/diagnostic/submit

POST /api/adaptive-sessions/{id}/roadmap/generate
GET  /api/adaptive-sessions/{id}/roadmap/preview
POST /api/adaptive-sessions/{id}/roadmap/activate

POST /api/adaptive-sessions/{id}/nodes/{node_id}/lesson
POST /api/adaptive-sessions/{id}/stages/{stage_id}/attempts

POST /api/adaptive-sessions/{id}/assessment/submit
GET  /api/adaptive-sessions/{id}/adaptation-proposals/current
POST /api/adaptive-sessions/{id}/adaptation-proposals/{proposal_id}/apply

GET  /api/generation-jobs/{job_id}
```

درخواست تولیدی پاسخ `202 Accepted` و `job_id` برمی‌گرداند.

## صف پایدار

به‌جای اجرای کارهای اصلی با `FastAPI BackgroundTasks`، یک رابط `GenerationQueue` و Worker جدا استفاده می‌شود:

- ثبت کار پیش از ارسال به Worker
- ذخیره مرحله و درصد پیشرفت
- Retry محدود و فاصله‌دار
- ادامه کار پس از ری‌استارت سرویس
- شناسایی و اجرای مجدد کار گیرکرده

اجرای تولید با `RQ 2.10.0` و `redis-py 8.0.1` روی Redis انجام می‌شود. این نسخه‌ها با Python 3.11 پروژه سازگارند و Worker در فرایندی جدا از API اجرا می‌شود.

## Idempotency و هم‌زمانی

- تولید نقشه، تولید درس و اعمال پیشنهاد `Idempotency-Key` می‌پذیرند.
- Retry شبکه یا دوبار کلیک نسخه تکراری ایجاد نمی‌کند.
- ویرایش نقشه `expected_version` می‌پذیرد.
- تغییر هم‌زمان نسخه باعث پاسخ `409 Conflict` می‌شود.

## تراکنش‌ها

این عملیات اتمیک هستند:

- فعال‌سازی نسخه نقشه
- ثبت پاسخ، ساخت شاهد و به‌روزرسانی تسلط
- اعمال پیشنهاد و ساخت نسخه جدید نقشه

## امنیت و مالکیت

- احراز هویت برای تمام endpointهای ماژول اجباری است.
- هر جلسه فقط برای صاحب آن قابل خواندن و تغییر است.
- مالکیت در Service و Query بررسی می‌شود، نه فقط فرانت.
- دسترسی مستقیم به node یا lesson بدون بررسی والد مجاز نیست.
- کتاب و مبحث با داده معتبر سمت سرور تطبیق داده می‌شوند.
- دستور کاربر نمی‌تواند محدودیت منبع یا پرامپت سیستمی را دور بزند.
- اطلاعات شخصی غیرضروری وارد لاگ یا سرویس مدل نمی‌شود.
- تولید محتوا و تعیین‌سطح Rate Limit دارند.

## گزارش وضعیت

اولویت با Server-Sent Events و مسیر جایگزین با Polling فاصله‌دار است.

وضعیت‌های کار:

- `queued`
- `retrieving_sources`
- `generating`
- `validating`
- `retrying`
- `succeeded`
- `failed`

## معیارهای پذیرش

- ری‌استارت API باعث گم‌شدن کار تولیدی نشود.
- درخواست تکراری خروجی تکراری نسازد.
- عملیات چندبخشی یا کامل ذخیره شود یا اصلاً ذخیره نشود.
- کاربر به جلسه، node یا درس کاربر دیگر دسترسی نداشته باشد.
- تغییر نسخه قدیمی با خطای تعارض کنترل‌شده رد شود.
- وضعیت تولید بدون بازبودن صفحه گفتگو قابل پیگیری باشد.
