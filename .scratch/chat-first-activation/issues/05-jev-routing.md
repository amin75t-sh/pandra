# 05 · تشخیص درس با Jev و انتخاب دستی در ابهام

Status: ready-for-agent

پیش‌نیازها — [01](01-grade-access.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/services/tutor_subject.py`، `backend/tests/test_tutor_subject.py`
- تغییر — `backend/app/services/tutor_service.py`
- آزمون بازگشت — `backend/tests/test_jev_rerank.py`، `backend/tests/test_primary_tutor.py`

## قرارداد ورودی و خروجی

TutorService.subjects(user) و ai.rag.clients.decide → choose_subject(text: str, candidates: list[SubjectInfo], *, manual: str | None, current: str | None) -> SubjectDecision(kind: selected|needs_subject|mismatch, subject: str | None, choices: list[str]).

## مراحل تحویل

- [ ] در `backend/tests/test_tutor_subject.py` آزمون `test_closed_set_and_manual_override` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert (manual.kind, manual.subject, calls_with_override) == ("selected", "شیمی", 0)
assert [tie.kind, outage.kind, off_topic.kind] == ["needs_subject", "needs_subject", "mismatch"]
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_tutor_subject.py
```

- [ ] available و for_learner را قبل از مدل اعمال کن. رشتهٔ ورودی دستی فقط از نام‌های مجاز نرمال شود. برای شروع بدون انتخاب، یک فراخوانی decide با کلیدهای داخلی و noul مستقل برای درس‌های در دسترس بساز. محتوای آزاد ورودی نقش داده دارد. فقط نام‌های کاتالوگ مجاز برگردند.

- [ ] آستانه و فاصلهٔ برنده را در یک تابع قابل آزمون نگه دار. پاسخ ناقص، عدد نامعتبر، چند برنده و قطع سرویس به انتخاب دستی برسند. در چت فعال زمینهٔ فعلی حفظ شود و ارجاع مبهم «چرا؟» تغییر درس ندهد. با نمونه‌های برچسب‌دار متن، رونویسی صوت، OCR و همپوشانی علوم نتیجه را گزارش کن. در CI فقط پاسخ ساختگی Jev.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_tutor_subject.py backend/tests/test_jev_rerank.py backend/tests/test_primary_tutor.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/services/tutor_subject.py backend/tests/test_tutor_subject.py backend/app/services/tutor_service.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 05 jev routing"
```
