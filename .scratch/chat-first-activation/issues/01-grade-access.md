# 01 · وضعیت پایه‌ها و ثبت علاقه‌مندی

Status: ready-for-agent

پیش‌نیازها — ندارد

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `backend/app/models/grade_interest.py`، `backend/app/services/grade_choices.py`، `backend/tests/test_grade_choices.py`
- تغییر — `backend/app/database.py`، `backend/app/schemas/auth.py`، `backend/app/api/routes/auth.py`، `backend/app/api/routes/billing_gate.py`، `backend/app/services/primary/access.py`
- آزمون بازگشت — `backend/tests/test_auth.py`، `backend/tests/test_primary_access.py`، `backend/tests/test_billing_route_coverage.py`

## قرارداد ورودی و خروجی

capabilities(user) + profile_complete(user) → grade_choices(user: User) -> list[GradeChoice] و register_interest(db: Session, user: User, grade: int) -> bool. GET /api/auth/capabilities فیلد افزایشی grades[{grade:1..12,label,state:available|interest|retry,requires_field:bool}] و POST /api/auth/grade-interest {grade} → {registered:true} با Bearer.

## مراحل تحویل

- [ ] در `backend/tests/test_grade_choices.py` آزمون `test_double_interest_and_outage` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```python
assert (len(grades), interest_rows, profile_complete(user)) == (12, 1, False)
assert (denied_5.state, broken_release_5.state, grade_10.requires_field) == ("interest", "retry", True)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_grade_choices.py
```

- [ ] فهرست ۱ تا ۱۲ را از وضعیت واقعی کاربر بساز. برای ۳ تا ۶ پرچم، مجوز، انتشار آماده و حداقل یک کتاب قابل استفاده را بررسی کن. خطای دسترسی به انتشار را از عدم مجوز جدا کن. ۱۰ تا ۱۲ رشته دارند. فیلدهای قدیمی را حفظ کن.

- [ ] جدول جدید با قید یکتای (user_id,grade) و زمان ثبت را در init_db وارد کن. درخواست تکراری حتی با دو اتصال موفق و یکتا باشد. ثبت برای پایهٔ فعال یا خطای موقت را رد کن. هیچ تغییری در User.grade، رضایت پیامک، اعتبار و فهرست مجاز نده. مسیر رایگان را در EXEMPT_ROUTES ثبت کن و کنترل هویت را مستقل نگه دار.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است.

```bash
rtk proxy env DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q backend/tests/test_grade_choices.py backend/tests/test_auth.py backend/tests/test_primary_access.py backend/tests/test_billing_route_coverage.py
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- backend/app/models/grade_interest.py backend/app/services/grade_choices.py backend/tests/test_grade_choices.py backend/app/database.py backend/app/schemas/auth.py backend/app/api/routes/auth.py backend/app/api/routes/billing_gate.py backend/app/services/primary/access.py
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 01 grade access"
```
