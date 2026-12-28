# 12 · خانهٔ چت، میان‌برها و بازگشت

Status: ready-for-agent

پیش‌نیازها — [10](10-guest-intent.md)، [11](11-auth-sheet.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `front/curve/src/pages/Home/ChatLanding.tsx`، `front/curve/src/pages/Home/homeActions.ts`، `front/curve/src/pages/Quiz/ExamHubPage.tsx`، `front/curve/test/chat-home.test.ts`
- تغییر — `front/curve/src/app/router.tsx`، `front/curve/src/pages/Home/HomePage.tsx`، `front/curve/src/pages/Home/components/FreeCreditNotice.tsx`، `front/curve/src/shared/components/AuthGuard.tsx`، `front/curve/src/shared/components/GuestGuard.tsx`، `front/curve/src/shared/components/ProfileCompletionGuard.tsx`، `front/curve/src/shared/components/BottomNav.tsx`، `front/curve/src/shared/components/NavIcon.tsx`، `front/curve/src/layouts/AppLayout.tsx`، `front/curve/src/pages/Tutor/components/TutorHistorySheet.tsx`، `front/curve/test/activation-b2.test.ts`
- آزمون بازگشت — `front/curve/test/in-app-host.test.ts`، `front/curve/test/activation-b2.test.ts`، `front/curve/test/primary.test.ts`

## قرارداد ورودی و خروجی

homeAction(action: HomeAction, auth: GateAuth): EntryIntent و latestChat(rows: ChatSession[]): ChatSession|null. /app/home عمومی، /app/tutor?session=<id> خصوصی، /app/exams مرکز آزمون.

## مراحل تحویل

- [ ] در `front/curve/test/chat-home.test.ts` آزمون `home_guest_member_and_native_focus` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```ts
assert.equal(latestChat([empty, newest, older])?.id, newest.id)
assert.equal(guestPrivateFetches + autoOpenedChats, 0)
assert.deepEqual(tabs, ["درسنامه","آزمون","پاندرابات","تمرکز","پروفایل"])
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/chat-home.test.ts
```

- [ ] ورود سرد / و لینک‌های قدیمی را بدون حلقه به خانه یا مقصد محافظت‌شده ببر. intent مسیر مجاز داخلی، query و دعوت را حفظ کند. مسیر پرداخت، اعلان و لینک امتحان قطع نشود. به مهمان دکمهٔ عکس، گالری، نوشتن و چهار میان‌بر ماکاپ بده. بدون عضویت حتی لینک بومی تمرکز و تاریخچه از ورود عبور کنند. تب وسط همیشه به خانه برسد.

- [ ] عضو نام، آخرین چت غیرخالی با toHistoryRow و زمان، منوی تاریخچه، هدیهٔ واقعی و اعلان‌ها را ببیند. کارت ادامه فقط با کلیک باز شود. مرکز آزمون از مقصدهای موجود و محدودیت پایه پیروی کند. تمرکز بومی، تایمر مایکت و b=none را رعایت کن. تست‌های وابسته به مکان قبلی JSX را با حفظ رفتار اصلاح کن.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است. پس از تست ماژول، build را برای بررسی نوع‌ها اجرا کن.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/chat-home.test.ts test/in-app-host.test.ts test/activation-b2.test.ts test/primary.test.ts
rtk pnpm --dir front/curve run build
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- front/curve/src/pages/Home/ChatLanding.tsx front/curve/src/pages/Home/homeActions.ts front/curve/src/pages/Quiz/ExamHubPage.tsx front/curve/test/chat-home.test.ts front/curve/src/app/router.tsx front/curve/src/pages/Home/HomePage.tsx front/curve/src/pages/Home/components/FreeCreditNotice.tsx front/curve/src/shared/components/AuthGuard.tsx front/curve/src/shared/components/GuestGuard.tsx front/curve/src/shared/components/ProfileCompletionGuard.tsx front/curve/src/shared/components/BottomNav.tsx front/curve/src/shared/components/NavIcon.tsx front/curve/src/layouts/AppLayout.tsx front/curve/src/pages/Tutor/components/TutorHistorySheet.tsx front/curve/test/activation-b2.test.ts
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 12 home navigation"
```
