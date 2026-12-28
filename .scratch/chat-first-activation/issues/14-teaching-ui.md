# 14 · کارت‌های حل، فرمول، اصلاح و پیگیری

Status: ready-for-agent

پیش‌نیازها — [13](13-turn-client.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `front/curve/src/pages/Tutor/components/TeachingCards.tsx`، `front/curve/src/pages/Tutor/teachingState.ts`، `front/curve/test/teaching-ui.test.ts`
- تغییر — `front/curve/src/pages/Tutor/TutorPage.tsx`، `front/curve/src/pages/Tutor/TutorPage.module.css`، `front/curve/src/pages/Tutor/ImageReadingCard.tsx`، `front/curve/src/shared/api/tutorApi.ts`، `front/curve/src/pages/Tutor/components/TutorSourcesSheet.tsx`، `front/curve/test/activation-b2.test.ts`
- آزمون بازگشت — `front/curve/test/tutor-readability.test.ts`، `front/curve/test/activation-b2.test.ts`

## قرارداد ورودی و خروجی

TeachingV1 و StepRef متناظر با ۰۷. initialCards(value:TeachingV1):CardState و reduceCards(state:CardState,event:CardEvent):CardState. TeachingCards({message,onAsk,onCorrect}):ReactElement با ارسال شناسهٔ پیام و focus دقیق به ۱۳.

## مراحل تحویل

- [ ] در `front/curve/test/teaching-ui.test.ts` آزمون `open_next_all_without_network` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```ts
assert.deepEqual(visibleSteps(initial), [["q1", 1]])
assert.equal(requestsAfterExpand.length, 0)
assert.deepEqual(focus, {message_id:"m",question_id:"q3",step_id:"s2"})
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/teaching-ui.test.ts
```

- [ ] کارت اول و قدم اول باز باشند. قدم بعدی، راه‌حل کامل یک مورد و نمایش همهٔ جواب‌ها فقط state محلی‌اند. کلیدگذاری با شناسهٔ پیام و مورد، پشتیبانی از RTL، aria-expanded، MarkdownText و منابع واقعی را حفظ کن. کارت ناقص علت و راهنما نشان دهد. برای پیام قدیمی متن و برای pending قدیمی کنترل تأیید قبلی بماند.

- [ ] هزینهٔ پیام اصلاح را از قیمت جاری نشان بده. متن خوانده‌شده قابل اصلاح باشد. اشتباه در اصلاح نباید پاسخ اصلی را حذف کند. پیشنهادها و درخواست «بیشتر توضیح بده» به کارت درست وصل شوند. قبل از ارسال شناسهٔ مرجع را اعتبارسنجی کن. آزمون رندر ۳۶۰ پیکسل، بازگشت از تاریخچه و تغییر ترتیب دو پاسخ در ۱۸ تکرار شود.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است. پس از تست ماژول، build را برای بررسی نوع‌ها اجرا کن.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/teaching-ui.test.ts test/tutor-readability.test.ts test/activation-b2.test.ts
rtk pnpm --dir front/curve run build
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- front/curve/src/pages/Tutor/components/TeachingCards.tsx front/curve/src/pages/Tutor/teachingState.ts front/curve/test/teaching-ui.test.ts front/curve/src/pages/Tutor/TutorPage.tsx front/curve/src/pages/Tutor/TutorPage.module.css front/curve/src/pages/Tutor/ImageReadingCard.tsx front/curve/src/shared/api/tutorApi.ts front/curve/src/pages/Tutor/components/TutorSourcesSheet.tsx front/curve/test/activation-b2.test.ts
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 14 teaching ui"
```
