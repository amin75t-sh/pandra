# 04 · تغییر دستی درس با حفظ تاریخچه

Status: ready-for-agent

پیش‌نیازها — [03](03-turn-receipts.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/services/tutor_scope.py`، `backend/tests/test_subject_segments.py`
- تغییر — `backend/app/models/tutor.py`، `backend/app/schemas/tutor.py`، `backend/app/services/tutor_service.py`، `backend/app/repositories/tutor_repository.py`، `backend/app/services/tutor_memory/legacy.py`، `backend/app/services/tutor_memory/mem0_store.py`، `backend/app/api/routes/tutor.py`، `backend/app/api/routes/billing_gate.py`، `backend/app/services/tutor_memory/base.py`
- آزمون بازگشت — `backend/tests/test_primary_access.py`، `backend/tests/test_primary_review_scope.py`، `backend/tests/test_tutor_memory_wiring.py`، `backend/tests/test_billing_route_coverage.py`

## قرارداد ورودی و خروجی

validate_session_access + resolve_scope → switch_subject(db: Session, user: User, session_id: str, subject: str, expected_revision: int) -> ChatSession. PATCH /api/app/tutor/sessions/{session_id}/subject {subject,expected_revision}. ChatSession.subject_revision و ChatMessage.subject_at_send, subject_revision.

## مراحل تحویل

- [ ] در `backend/tests/test_subject_segments.py` آزمون `test_manual_switch_never_contaminates_context` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert after.id == before.id and after.subject_revision == 1
assert (old.subject_at_send, recalled_old_notes, stale.status_code) == ("ریاضی", [], 409)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_subject_segments.py
```

- [ ] ستون‌های اختیاری و مقدار خواندن پیش‌فرض revision=0 اضافه کن. در اولین تغییر، برچسب تاریخچهٔ قبلی را تثبیت کن. مالکیت، نسخهٔ مورد انتظار، درس مجاز، ثبات پایه و انتشار دبستان را بررسی کن. تغییر دستی با همان شناسه و افزایش اتمی نسخه انجام شود. برای چت مرور امتحان با منبع قفل‌شده تغییر مجاز نیست.

- [ ] در history و منابع گذشته دست نبر. فیلتر زمینهٔ مدل، حافظهٔ قدیمی و Mem0، تمرین، خوانش و پیشنهاد فعال را به بخش جاری محدود کن. نتیجهٔ دیررس بخش قبلی وارد بخش جدید نشود. برای تغییر هنگام ارسال فعال، هم‌زمانی و دو بار انتخاب یک درس آزمون بگذار. این endpoint بدون کسر و احرازشده است.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_subject_segments.py backend/tests/test_primary_access.py backend/tests/test_primary_review_scope.py backend/tests/test_tutor_memory_wiring.py backend/tests/test_billing_route_coverage.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/services/tutor_scope.py backend/tests/test_subject_segments.py backend/app/models/tutor.py backend/app/schemas/tutor.py backend/app/services/tutor_service.py backend/app/repositories/tutor_repository.py backend/app/services/tutor_memory/legacy.py backend/app/services/tutor_memory/mem0_store.py backend/app/api/routes/tutor.py backend/app/api/routes/billing_gate.py backend/app/services/tutor_memory/base.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 04 subject segments"
```
