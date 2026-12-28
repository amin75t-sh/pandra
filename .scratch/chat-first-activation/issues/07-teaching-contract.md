# 07 · قرارداد پاسخ آموزشی و خواندن تاریخچه

Status: ready-for-agent

پیش‌نیازها — [04](04-subject-segments.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/schemas/teaching.py`، `backend/app/services/teaching.py`، `backend/tests/test_teaching_contract.py`
- تغییر — `backend/app/models/tutor.py`، `backend/app/schemas/tutor.py`، `backend/app/repositories/tutor_repository.py`، `backend/app/services/tutor_service.py`، `backend/app/services/analytics/events.py`، `backend/app/services/analytics/activation_report.py`
- آزمون بازگشت — `backend/tests/test_activation_report.py`، `backend/tests/test_activation_api.py`، `backend/tests/test_tutor_readability.py`

## قرارداد ورودی و خروجی

TeachingV1 و StepRef طبق برنامه. encode_teaching(value: TeachingV1) -> dict و fallback_text(value: TeachingV1) -> str. ChatMessage.teaching: TeachingV1 | None روی پاسخ، تاریخچه و دادهٔ done.

## مراحل تحویل

- [ ] در `backend/tests/test_teaching_contract.py` آزمون `test_teaching_round_trip_and_old_pending` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert reloaded.teaching == delivered.teaching and reloaded.text.strip()
assert legacy.teaching is None and not is_real_answer(pending)
assert is_real_answer(real_photo) and not is_real_answer(all_blocked)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_teaching_contract.py
```

- [ ] ستون JSON اختیاری teaching روی TutorMessage با خواندن امن نسخهٔ ناشناخته اضافه کن. ساخت مدل، افزودن پیام، _build_chat_message و تمام serializerها را هماهنگ کن. برای سابقه و کلاینت قدیمی متن خوانای کامل تولید کن. خوانش قابل ویرایش عکس جدید زیر teaching نگهداری شود تا فیلد قدیمی image_reading به‌اشتباه پاسخ را رد نکند.

- [ ] در گزارش برخط و تاریخی تعریف مشترک بگذار. کارت دارای قدم معتبر پاسخ محسوب می‌شود. pending، راهنمایی بدون شاهد و رفع ابهام به‌تنهایی پاسخ نیستند. پیام‌های قدیمی، منابع، نمودارها و آزمون‌های موجود را قابل خواندن نگه دار.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_teaching_contract.py backend/tests/test_activation_report.py backend/tests/test_activation_api.py backend/tests/test_tutor_readability.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/schemas/teaching.py backend/app/services/teaching.py backend/tests/test_teaching_contract.py backend/app/models/tutor.py backend/app/schemas/tutor.py backend/app/repositories/tutor_repository.py backend/app/services/tutor_service.py backend/app/services/analytics/events.py backend/app/services/analytics/activation_report.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 07 teaching contract"
```
