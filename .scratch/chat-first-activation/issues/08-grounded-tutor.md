# 08 · تدریس مرحله‌ای فقط با شواهد معتبر

Status: ready-for-agent

پیش‌نیازها — [06](06-photo-reading.md)، [07](07-teaching-contract.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/services/teaching_generator.py`، `backend/tests/test_grounded_teaching.py`
- تغییر — `backend/app/services/tutor_rag_service.py`، `backend/app/services/primary/tutor.py`، `ai/rag/retrieve.py`، `ai/config/prompts.yaml`، `ai/primary/prompts/tutor.yaml`، `backend/app/services/tutor_service.py`
- آزمون بازگشت — `backend/tests/test_primary_tutor.py`، `backend/tests/test_tutor_rag.py`، `backend/tests/test_tutor_figures.py`، `backend/tests/test_extracted_chapters.py`

## قرارداد ورودی و خروجی

generate_teaching(*, user: User, session: TutorSession, questions: list[PhotoQuestion], focus: StepRef | None) -> TeachingV1. متن و رونویسی صوت یک آیتم با شناسهٔ پایدار می‌سازند. V1 از TutorRagService و دبستان از PrimaryTutor با scope مصوب استفاده می‌کند.

## مراحل تحویل

- [ ] در `backend/tests/test_grounded_teaching.py` آزمون `test_reject_wrong_book_and_preserve_good_card` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert [c.status for c in result.cards] == ["solved", "insufficient"]
assert result.cards[1].steps == [] and result.cards[1].final is None
assert len(result.cards[0].suggestions) <= 3 and general_knowledge_calls == 0
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_grounded_teaching.py
```

- [ ] فقط کتاب رسمی مجاز همان درس، پایه و رشته یا انتشار مهرشدهٔ دبستان را وارد زمینه کن. مسیر _image_hits با تکرار روی همهٔ پایه‌ها و direct بدون سند در generate_image_teaching_reply را برای آموزش در هر دو مسیر جدید و قدیمی ببند. سؤال کاربر مدرک درسی نیست. قبل از نمایش، شماره‌های ارجاع هر مورد را با شواهد واقعی همان مورد تطبیق بده. با نبود شاهد پیام راهنما بده.

- [ ] همهٔ قدم‌ها، جواب نهایی و پیشنهادهای مختص سؤال را در یک پاسخ کاربر تولید کن. قالب خروجی، شناسه و شماره‌ها، فرمول، منبع جعلی و خروجی بریده را اعتبارسنجی کن. لحن و مثال متناسب با پایه و نام کوتاه گاه‌به‌گاه. برای تأیید کیفیت، آزمون فهرست کتاب و درس ۵ جغرافیای دهم با مدرک ساختگی معتبر، شکل، پرسش دربارهٔ قدم و آزمون موجود را بگنجان. مسیر درخواست صریح آزمون و درسنامه را حفظ کن.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_grounded_teaching.py backend/tests/test_primary_tutor.py backend/tests/test_tutor_rag.py backend/tests/test_tutor_figures.py backend/tests/test_extracted_chapters.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/services/teaching_generator.py backend/tests/test_grounded_teaching.py backend/app/services/tutor_rag_service.py backend/app/services/primary/tutor.py ai/rag/retrieve.py ai/config/prompts.yaml ai/primary/prompts/tutor.yaml backend/app/services/tutor_service.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 08 grounded tutor"
```
