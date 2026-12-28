# 02 · مسیر مهمان و پیوند امن رویدادها

Status: ready-for-agent

پیش‌نیازها — ندارد

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/services/analytics/visits.py`، `backend/tests/test_visit_events.py`
- تغییر — `backend/app/models/analytics.py`، `backend/app/api/routes/analytics.py`، `backend/app/api/routes/auth.py`، `backend/app/schemas/auth.py`، `backend/app/api/routes/billing_gate.py`، `backend/app/services/analytics/events.py`
- آزمون بازگشت — `backend/tests/test_activation_api.py`، `backend/tests/test_billing_route_coverage.py`

## قرارداد ورودی و خروجی

POST /api/app/analytics/visits → {visit_id,token} با ورودی {install_id,open_id,channel,version}، POST /api/app/analytics/visits/events با Visit-Token و {event_id,type,entry,input_kind?} → 204. bind_visit(db: Session, token: str, user_id: str) -> bool در verify-otp یا POST /api/app/analytics/visits/bind احرازشده برای عضو قبلی.

## مراحل تحویل

- [ ] در `backend/tests/test_visit_events.py` آزمون `test_shared_install_cannot_rebind` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert (opens_for_retry, bound_accounts, forged_answer.status_code) == (1, 1, 422)
assert first_owner_after_second_login == first_owner_before
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_visit_events.py
```

- [ ] در مدل‌های analytics برای بازدید، رویداد مهمان و انتساب اولین منبع حساب جدول افزایشی بساز. install_id و open_id تصادفی را به کلید مستعار تبدیل کن. ایجاد تکراری همان بازدید و شناسهٔ یکسان بدهد. اتصال یک‌طرفه به user_key فقط پس از احراز، از توکن تصادفی کوتاه‌عمر سمت سرور و ذخیرهٔ digest استفاده کند. ورود موفق نباید به آماده بودن آمار وابسته شود.

- [ ] واژگان بخش سنجش را با مدل بسته، سقف اندازه و محدودیت نرخ اعمال کن. ورودی تلفن، متن آزاد، آدرس فایل، موفقیت جعلی یا بازدید غیرمجاز رد شود. کلید نامعتبر در ثبت آمار خطای عمومی دهد. ورود و پروفایل موفق را از خود سرور پس از commit ثبت کن. مسیرها را در billing_gate دسته‌بندی کن. آمار قدیمی بدون بازدید معتبر همچنان قابل خواندن است.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_visit_events.py backend/tests/test_activation_api.py backend/tests/test_billing_route_coverage.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/services/analytics/visits.py backend/tests/test_visit_events.py backend/app/models/analytics.py backend/app/api/routes/analytics.py backend/app/api/routes/auth.py backend/app/schemas/auth.py backend/app/api/routes/billing_gate.py backend/app/services/analytics/events.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 02 visit events"
```
