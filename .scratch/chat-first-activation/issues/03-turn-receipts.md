# 03 · ارسال تکرارناپذیر و دفتر اعتبار

Status: ready-for-agent

پیش‌نیازها — ندارد

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/models/tutor_turn.py`، `backend/app/services/tutor_turns.py`، `backend/tests/test_turn_receipts.py`
- تغییر — `backend/app/database.py`، `backend/app/repositories/tutor_repository.py`، `backend/app/services/billing/entitlement_service.py`، `backend/app/services/billing/credit_service.py`
- آزمون بازگشت — `backend/tests/test_free_credit_policy.py`، `backend/tests/test_paywall_tutor_roadmap.py`، `backend/tests/test_tutor_guard_refund.py`

## قرارداد ورودی و خروجی

EntitlementService.reserve/release + TutorRepository → claim_turn(db: Session, user_id: str, request_id: UUID, payload_hash: str) -> TurnClaim و complete_turn(db: Session, turn: TutorTurn, user_msg: TutorMessage, ai_msg: TutorMessage) -> None. قرارداد وضعیت در برنامهٔ اصلی.

## مراحل تحویل

- [ ] در `backend/tests/test_turn_receipts.py` آزمون `test_double_submit_lost_reply_and_replay` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert (len(saved_pairs), debit_count, generated_count) == (1, 1, 1)
assert first.ai.id == replay.ai.id
assert different_payload.status_code == 409
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_turn_receipts.py
```

- [ ] با دیتابیس موقت فایل‌محور و دو اتصال، قید یکتای (user_id,request_id)، وضعیت، شناسهٔ پیام‌ها، ارجاع رزرو و روز تهران را قبل از فراخوانی گران ثبت کن. درخواست هم‌زمان وارد کار مدل نشود. تکرار نتیجه را از پیام‌های مالک بساز. کلید یکسان با بدنهٔ متغیر رد شود.

- [ ] ذخیرهٔ جفت پیام، پیوند رسانه و اتمام رسید را با flush در یک واحد اتمی ممکن کن. add_message فعلی commit داخلی دارد. مسیر قدیمی را نشکن. خروجی نامعتبر و خطای مدل را یک بار پس بده. در قطع پردازش پس از رزرو وضعیت نامشخص را از روی ref و پیام‌های ثبت‌شده تطبیق بده. قبل از تعیین تکلیف، کسر مجدد ممنوع است. تست را برای آخرین اعتبار، عبور از نیمه‌شب، پاسخ غیرقابل‌محاسبه و حذف چت هم اجرا کن.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_turn_receipts.py backend/tests/test_free_credit_policy.py backend/tests/test_paywall_tutor_roadmap.py backend/tests/test_tutor_guard_refund.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/models/tutor_turn.py backend/app/services/tutor_turns.py backend/tests/test_turn_receipts.py backend/app/database.py backend/app/repositories/tutor_repository.py backend/app/services/billing/entitlement_service.py backend/app/services/billing/credit_service.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 03 turn receipts"
```
