# 09 · اتصال ارسال، حل مستقیم و اصلاح عکس

Status: ready-for-agent

پیش‌نیازها — [03](03-turn-receipts.md)، [04](04-subject-segments.md)، [05](05-jev-routing.md)، [06](06-photo-reading.md)، [07](07-teaching-contract.md)، [08](08-grounded-tutor.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/services/tutor_dispatch.py`، `backend/app/schemas/tutor_turn.py`، `backend/tests/test_turn_api.py`
- تغییر — `backend/app/api/routes/tutor.py`، `backend/app/api/routes/billing_gate.py`، `backend/app/services/tutor_service.py`، `backend/app/repositories/tutor_repository.py`، `backend/app/services/analytics/events.py`
- آزمون بازگشت — `backend/tests/test_tutor_image_flow.py`، `backend/tests/test_tutor_service_image_flow.py`، `backend/tests/test_tutor_voice_api.py`، `backend/tests/test_tutor_guard_refund.py`، `backend/tests/test_primary_images.py`، `backend/tests/test_billing_route_coverage.py`

## قرارداد ورودی و خروجی

dispatch_turn(db: Session, user: User, req: TurnRequest) -> TurnResult. POST /api/app/tutor/turns و GET /api/app/tutor/turns/{request_id} طبق قرارداد اصلی. برای پخش متنی Accept: text/event-stream روی POST.

## مراحل تحویل

- [ ] در `backend/tests/test_turn_api.py` آزمون `test_guest_resume_mixed_photo_then_followup` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert (vision_calls, len(cards), charges, pending_count) == (1, 2, 1, 0)
assert [c.number for c in cards] == ["۱", "۳"]
assert follow.session.id == first.session.id and correction.image_debits == 0
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_turn_api.py
```

- [ ] ثبت POST به صورت HANDLER_RESOLVED و GET فقط‌خواندنیِ مالک. پیش از هزینه، احراز، کامل بودن پروفایل، مالکیت و مصرف قبلی فایل، نسخهٔ درس و StepRef را بررسی کن. پس از claim مسیر انتخاب درس، عکس چنددرسی، ساخت چت فقط با شروع صریح، تدریس، commit جفت پیام و analytics را طبق قرارداد متصل کن. وضعیت مبهم و خطا نباید چت خالی یا کسر رهاشده بسازند.

- [ ] برای اصلاح، خوانش ذخیره‌شده را با متن کاربر بازبینی کن. نسخهٔ قبلی تا موفقیت باقی بماند. متن اصلاحی با هزینهٔ پیام و بدون OCR دوم پردازش شود. تست قطع قبل و بعد از commit، replay، ۴۰۲، خطای ۴۲۲، انقضای تصویر، صدای بیگانه، pending قدیمی، سؤال ۲ خارج از درس، رد تغییر و نمونه‌های primary را اضافه کن. قرارداد قدیمی /messages و SSE، تمرین، فهرست و مرور امتحان را نشکن.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_turn_api.py backend/tests/test_tutor_image_flow.py backend/tests/test_tutor_service_image_flow.py backend/tests/test_tutor_voice_api.py backend/tests/test_tutor_guard_refund.py backend/tests/test_primary_images.py backend/tests/test_billing_route_coverage.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/services/tutor_dispatch.py backend/app/schemas/tutor_turn.py backend/tests/test_turn_api.py backend/app/api/routes/tutor.py backend/app/api/routes/billing_gate.py backend/app/services/tutor_service.py backend/app/repositories/tutor_repository.py backend/app/services/analytics/events.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 09 turn api"
```
