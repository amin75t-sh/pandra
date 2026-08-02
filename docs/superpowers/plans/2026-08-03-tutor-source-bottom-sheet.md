# Tutor Source Bottom Sheet Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** زیر هر پاسخ grounded چت، دکمهٔ مراجع اضافه شود و متن کامل منابع همان پیام در Bottom Sheet کارت‌های بازشونده نمایش داده شود.

**Architecture:** کامپوننت مستقل `TutorSourcesSheet` آرایهٔ موجود `EvidenceSource[]` را می‌گیرد و Drawer/Accordionها را رندر می‌کند. `TutorPage` فقط sourceهای پیام انتخاب‌شده، وضعیت Sheet و دکمهٔ بازکنندهٔ هر پیام را مدیریت می‌کند؛ API و بک‌اند تغییر نمی‌کنند.

**Tech Stack:** React 19، TypeScript 6، MUI 9 (`Drawer`, `Accordion`)، کامپوننت‌های shared پروژه.

## Global Constraints

- طبق درخواست کاربر تست جدید نوشته و test suite اجرا نمی‌شود.
- فقط TypeScript type-check و `git diff --check` اجرا می‌شوند.
- متن کامل `EvidenceSource.content` بدون خلاصه‌سازی نمایش داده می‌شود.
- `chunk_id` و `relevance_score` در UI دانش‌آموز نمایش داده نمی‌شوند.
- دکمه و Sheet فقط از `ChatMessage.evidence.sources` موجود استفاده می‌کنند.

---

### Task 1: ساخت کامپوننت مستقل منابع

**Files:**
- Create: `front/curve/src/pages/Tutor/components/TutorSourcesSheet.tsx`

**Interfaces:**
- Consumes: `open: boolean`, `sources: EvidenceSource[]`, `onClose: () => void`.
- Produces: Bottom Sheet دسترس‌پذیر با Accordion تک‌انتخابی و منبع اول باز.

- [ ] `TutorSourcesSheetProps` و state شمارهٔ منبع باز را تعریف کن؛ با هر بار بازشدن مقدار را به `0` برگردان.
- [ ] MUI `Drawer` با anchor پایین، حداکثر عرض ۴۳۰ و حداکثر ارتفاع ۸۰vh بساز.
- [ ] header شامل drag handle، عنوان، تعداد فارسی منابع و دکمهٔ بستن با `aria-label="بستن مراجع"` بساز.
- [ ] هر source را در Accordion با header شامل `منبع N`، کتاب، پایه و صفحه رندر کن.
- [ ] metadata اختیاری فصل/بخش/بازهٔ صفحه را فقط در صورت وجود نمایش بده.
- [ ] متن کامل source را با `whiteSpace: 'pre-wrap'`, `dir="auto"` و fallback «متن این منبع در دسترس نیست.» رندر کن.
- [ ] فقط یک Accordion را هم‌زمان باز نگه دار و هنگام empty شدن sources، `onClose` را صدا بزن.

### Task 2: اتصال Sheet به پیام‌های TutorPage

**Files:**
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`

**Interfaces:**
- Consumes: `TutorSourcesSheet` از Task 1 و `ChatMessage.evidence.sources`.
- Produces: دکمهٔ مستقل `مراجع (N)` برای هر پاسخ AI دارای evidence.

- [ ] state `activeSources` و وضعیت بازبودن Sheet را به TutorPage اضافه کن.
- [ ] بعد از bubble هر پیام AI و قبل از next actions، دکمهٔ outline دارای آیکن کتاب بساز.
- [ ] تعداد را با `toFa` نمایش بده و aria-label شامل تعداد منبع قرار بده.
- [ ] کلیک، فقط sourceهای همان پیام را در state قرار دهد و Sheet را باز کند.
- [ ] `TutorSourcesSheet` را یک بار در انتهای صفحه رندر کن و در close، state را پاک کن.
- [ ] برای پیام بدون source هیچ دکمه‌ای رندر نکن.

### Task 3: بررسی غیرتستی و commit

**Files:**
- Review: `front/curve/src/pages/Tutor/components/TutorSourcesSheet.tsx`
- Review: `front/curve/src/pages/Tutor/TutorPage.tsx`

- [ ] از `front/curve` فرمان `./node_modules/.bin/tsc --noEmit` را اجرا کن و exit code 0 بگیر.
- [ ] `git diff --check` را اجرا کن و خطای whitespace نداشته باش.
- [ ] diff را با معیارهای سند طراحی بازبینی کن: دکمه فقط برای evidence، منبع اول باز، یک Accordion باز، متن کامل و metadata اختیاری.
- [ ] فقط دو فایل اجرایی را با پیام `feat: show tutor sources in bottom sheet` commit کن.
