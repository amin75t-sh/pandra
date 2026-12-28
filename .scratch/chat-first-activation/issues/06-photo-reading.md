# 06 · خوانش اولیه و جدا کردن تمرین‌های هم‌درس

Status: ready-for-agent

پیش‌نیازها — [05](05-jev-routing.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/services/photo_questions.py`، `backend/tests/test_photo_questions.py`
- تغییر — `backend/app/services/image_reading_service.py`، `backend/app/services/primary/vision.py`، `ai/rag/vision.py`، `ai/config/prompts.yaml`، `ai/primary/prompts/vision.yaml`
- آزمون بازگشت — `backend/tests/test_image_reading_service.py`، `backend/tests/test_primary_images.py`

## قرارداد ورودی و خروجی

read_for_routing(user: User, attachment: TutorAttachment, caption: str) -> PhotoReading و select_questions(reading: PhotoReading, caption: str, subject: str) -> list[PhotoQuestion]. هر PhotoQuestion دارای id، number، text، subject و unclear است.

## مراحل تحویل

- [ ] در `backend/tests/test_photo_questions.py` آزمون `test_mixed_page_respects_explicit_number` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert [q.number for q in selected_math] == ["۱", "۳"]
assert requested_2_in_math == [] and vision_calls == 1
assert not any("فیزیک" in q.text for q in selected_math)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_photo_questions.py
```

- [ ] خوانش را قبل از انتخاب درس با مسیر مستقل مناسب پایه انجام بده. برای دبستان مسیر neutral وابسته به پایه و انتشار مجاز را کنار read_primary بساز و قبل از حل دوباره scope را کنترل کن. موضوع هر تمرین و متن کاملش را در ورودی جدید حفظ کن. از questions قدیمی با num/summary/topic و تک‌سؤال هم پشتیبانی کن.

- [ ] اول شمارهٔ صریح با رقم فارسی، عربی یا لاتین، سپس درس و خوانایی را فیلتر کن. ترتیب و شماره را نگه دار. برای درس دیگر هیچ کارت یا اقدام نساز. متن تمرین غیرمرتبط وارد بازیابی نشود. مورد مبهم را حدس نزن. برش خاموش ۱۵ مورد در _norm_questions را برای ورودی جدید رفع کن و برای ورودی طولانی، خروجی ناقص یا غیرقابل خواندن آزمون بگذار.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_photo_questions.py backend/tests/test_image_reading_service.py backend/tests/test_primary_images.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/services/photo_questions.py backend/tests/test_photo_questions.py backend/app/services/image_reading_service.py backend/app/services/primary/vision.py ai/rag/vision.py ai/config/prompts.yaml ai/primary/prompts/vision.yaml
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 06 photo reading"
```
