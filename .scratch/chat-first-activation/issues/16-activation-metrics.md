# 16 · محاسبهٔ قیف، بازگشت و مقایسهٔ نسخه‌ها

Status: ready-for-agent

پیش‌نیازها — [01](01-grade-access.md)، [02](02-visit-events.md)، [09](09-turn-api.md)، [15](15-entry-tracking.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/services/analytics/entry_report.py`، `backend/tests/test_entry_report.py`
- تغییر — `backend/app/services/analytics/activation_report.py`، `backend/app/services/analytics/events.py`، `backend/app/api/routes/analytics.py`، `backend/app/api/routes/tutor.py`
- آزمون بازگشت — `backend/tests/test_activation_api.py`، `backend/tests/test_activation_report.py`، `backend/tests/test_activation_gaps.py`

## قرارداد ورودی و خروجی

build_entry_report(db: Session, start: datetime, end: datetime, *, cutoff: datetime, filters: EntryFilters) -> EntryReport. قرارداد خروجی و مثال عددی در برنامه. از رخدادهای ۰۲ و ۰۹ و قرارداد ۱۵ استفاده کن.

## مراحل تحویل

- [ ] در `backend/tests/test_entry_report.py` آزمون `test_two_denominators_and_maturity` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert (r.eligible_installs, r.seen_24h, r.within_5m) == (4, 2, 1)
assert r.signup_count == 3 and r.immature_installs == 1
assert r.previous.seen_24h is None
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_entry_report.py
```

- [ ] پیوند رخداد آموزشی به visit، پیام و نسخه را روی سرور کنترل کن. کاربر دیگر، سؤال جعلی و شناسهٔ پیام قدیمی نباید شاهد معتبر بسازند. دوره و شاخهٔ ورود را پیش از گروه‌بندی مشخص کن. اولین شاهد معتبر را بعد از ذخیره و با همان شناسهٔ پیام تطبیق بده. دادهٔ گمشده را صفر نکن. از query گروهی و ایندکس استفاده کن.

- [ ] نرخ افت هر شاخه، تفکیک‌های مصوب، تقاضای یکتا، افراد درگیر خطا و تعداد خطا، پوشش ناقص، تأخیر، روز بعد، روز هفتم و ۱۶۸ ساعت مستقل را پیاده کن. تست مرز تهران، زمان مساوی، مخرج صفر، حذف مدیر و تست، مشتری قدیمی، دو دستگاه یک حساب و یک مرورگر با دو حساب را اضافه کن. گزارش‌های قبلی بدون تغییر معنا کار کنند.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_entry_report.py backend/tests/test_activation_api.py backend/tests/test_activation_report.py backend/tests/test_activation_gaps.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/services/analytics/entry_report.py backend/tests/test_entry_report.py backend/app/services/analytics/activation_report.py backend/app/services/analytics/events.py backend/app/api/routes/analytics.py backend/app/api/routes/tutor.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 16 activation metrics"
```
