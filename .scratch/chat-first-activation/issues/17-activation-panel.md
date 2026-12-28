# 17 · داشبورد ادمین و گزارش قبل و بعد

Status: ready-for-agent

پیش‌نیازها — [16](16-activation-metrics.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/admin/activation_dashboard.py`، `backend/tests/test_activation_dashboard.py`
- تغییر — `backend/app/admin/activation_panel.py`
- آزمون بازگشت — `backend/tests/test_admin_panel.py`، `backend/tests/test_activation_gaps.py`

## قرارداد ورودی و خروجی

ActivationView در /activation و GET نسبی /api/entry-report?start=&end=&cutoff=&version=&compare_version= همراه EntryFilters → EntryReport تجمیعی. دسترسی با همان can_read و Tier فعلی.

## مراحل تحویل

- [ ] در `backend/tests/test_activation_dashboard.py` آزمون `test_admin_only_aggregate_and_missing_baseline` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert denied.status_code in {302, 401, 403}
assert not ({"phone","user_key","visit_id","text","attachment_url"} & nested_keys(report))
assert report["previous"]["seen_24h"] is None
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_activation_dashboard.py
```

- [ ] به صفحهٔ موجود فیلترهای بازه، دو نسخه، کانال، پایه، رشته، درس و نوع سؤال اضافه کن. محاسبه را مثل گزارش موجود در threadpool اجرا کن. بازهٔ معکوس یا فیلتر ناشناخته را رد کن. همهٔ endpointها به نقش خواندن پنل نیاز دارند.

- [ ] جدول راست‌به‌چپ مراحل با تعداد، درصد از کل و افت مرحله، خطاها، زمان‌ها، بازگشت، علاقه‌مندی، تعداد نابالغ، مقایسهٔ همسان و وضعیت «داده نداریم» نمایش بده. گزارش علت، هدیه، بازخورد و ۱۶۸ ساعت در دسترس بمانند. متن‌های غیرقابل اعتماد با textContent نمایش داده شوند. گزارش بدون داده و نمونهٔ عددی ۱۶ را در مرورگر بررسی کن.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_activation_dashboard.py backend/tests/test_admin_panel.py backend/tests/test_activation_gaps.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/admin/activation_dashboard.py backend/tests/test_activation_dashboard.py backend/app/admin/activation_panel.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 17 activation panel"
```
