# 18 · آزمون یکپارچه و آمادگی انتشار واحد

Status: ready-for-agent

پیش‌نیازها — [15](15-entry-tracking.md)، [17](17-activation-panel.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `front/curve/scripts/chat-entry-smoke.mjs`، `docs/superpowers/plans/chat-first-release-checklist.md`، `backend/tests/test_chat_release.py`
- تغییر — `front/curve/package.json`، `front/curve/pnpm-lock.yaml`
- آزمون بازگشت — `backend/tests/test_billing_route_coverage.py`، `backend/tests/test_primary_access.py`، `backend/tests/test_free_credit_policy.py`، `backend/tests/test_activation_api.py`

## قرارداد ورودی و خروجی

آزمون TestClient با OTP توسعه، پایگاه موقت و مدل‌های ساختگی. اجرای مرورگر با pnpm run test:chat-entry روی Vite محلی و مسیرهای mock شده. خروجی چک‌لیست شامل نسخه، نتیجه، شاهد و محدودیت هر محیط.

## مراحل تحویل

- [ ] در `backend/tests/test_chat_release.py` آزمون `test_upgrade_retry_and_legacy_history` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert (saved_solution_cards, billed_turns, display_witnesses) == (2, 1, 1)
assert old_client_readable and old_pending_confirmable
assert no_leaked_draft and no_automatic_subject_switch
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_chat_release.py
```

- [ ] مسیر عکس مهمان تا ورود، کد اشتباه، لغو و ادامه، حساب ناقص، چت دستی، پاسخ چندکارت، اصلاح، ۴۰۲، refresh، قطع شبکه، ورود حساب دیگر و گزارش نهایی را با دادهٔ مصنوعی به هم وصل کن. مهاجرت را دوبار روی نمونهٔ قدیمی اجرا کن. rollback روی کپی داده تمرین شود. در تست مرورگر از Playwright به‌عنوان ابزار dev استفاده کن و تغییر lockfile را فقط در صورت نیاز وارد کن.

- [ ] چک‌لیست انتهای برنامه و نمونهٔ عددی داشبورد را اجرا کن. ابعاد، فرمول، چیدمان و وضعیت‌های خطا را تصویر بگیر. موارد فاقد دستگاه یا سرویس واقعی را صریحاً «آزموده نشده» بزن. برای انتشار عمومی یک شناسهٔ نسخه و یک نقطهٔ بازگشت بنویس. هیچ deploy، پرداخت، پیامک یا تغییر پرچم واقعی انجام نده.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_chat_release.py backend/tests/test_billing_route_coverage.py backend/tests/test_primary_access.py backend/tests/test_free_credit_policy.py backend/tests/test_activation_api.py
rtk pnpm --dir front/curve run test:chat-entry
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- front/curve/scripts/chat-entry-smoke.mjs backend/tests/test_chat_release.py front/curve/package.json front/curve/pnpm-lock.yaml
rtk git add -f -- docs/superpowers/plans/chat-first-release-checklist.md
rtk git diff --cached --stat
rtk git commit -m "test(chat-first): 18 release check"
```
