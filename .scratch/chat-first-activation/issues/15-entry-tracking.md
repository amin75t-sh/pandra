# 15 · رویدادهای مسیر مهمان، نمایش و تعامل

Status: ready-for-agent

پیش‌نیازها — [02](02-visit-events.md)، [14](14-teaching-ui.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `front/curve/src/shared/entry/visit.ts`، `front/curve/test/entry-tracking.test.ts`
- تغییر — `front/curve/src/main.tsx`، `front/curve/src/shared/api/analyticsApi.ts`، `front/curve/src/shared/api/authApi.ts`، `front/curve/src/shared/context/AuthProvider.tsx`، `front/curve/src/shared/entry/AuthSheet.tsx`، `front/curve/src/pages/Home/ChatLanding.tsx`، `front/curve/src/pages/Tutor/turnController.ts`، `front/curve/src/pages/Tutor/components/TeachingCards.tsx`، `front/curve/src/pages/Tutor/TutorPage.tsx`
- آزمون بازگشت — `front/curve/test/in-app-host.test.ts`، `front/curve/test/activation-b2.test.ts`

## قرارداد ورودی و خروجی

startVisit(channel: Channel, version:string):Promise<void>، trackEntry(e:EntryEvent):void و witnessStep(messageId:string,questionId:string,stepId:string):void طبق واژگان برنامه و ۰۲.

## مراحل تحویل

- [ ] در `front/curve/test/entry-tracking.test.ts` آزمون `first_display_is_visible_owned_and_unique` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```ts
assert.deepEqual(channels, ["myket","bazaar","web","unknown"])
assert.equal(visibleStepWitnesses, 1)
assert.equal(historyOnlyWitnesses + privateFieldsSent, 0)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/entry-tracking.test.ts
```

- [ ] پس از resolveInAppHost و پیش از redirect کانال را ثبت کن. از پیش‌فرض پرداخت بازار برای انتساب استفاده نکن. source و نسخه در StrictMode و رفرش تکراری نشوند. پیش از ورود فقط مسیر مهمان را فراخوانی کن. هنگام ورود مستقیم، کاربر جدید، کاربر قدیمی و خروج، شناسه و پیوند را طبق قرارداد مدیریت کن.

- [ ] اولین شروع نوشتن، انتخاب عکس، مقصد، کد، پایه، خطای آپلود، شروع ارسال، نمایش و بازشدن محلی را در نقاط واقعی ثبت کن. فقط برای قدم معتبر قابل مشاهده از پاسخ جاری، پس از render شاهد بساز. پایان تایپ همهٔ متن و قدم اول دو رویداد مجزایند. خطای آمار نباید چت را مسدود کند.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است. پس از تست ماژول، build را برای بررسی نوع‌ها اجرا کن.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/entry-tracking.test.ts test/in-app-host.test.ts test/activation-b2.test.ts
rtk pnpm --dir front/curve run build
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- front/curve/src/shared/entry/visit.ts front/curve/test/entry-tracking.test.ts front/curve/src/main.tsx front/curve/src/shared/api/analyticsApi.ts front/curve/src/shared/api/authApi.ts front/curve/src/shared/context/AuthProvider.tsx front/curve/src/shared/entry/AuthSheet.tsx front/curve/src/pages/Home/ChatLanding.tsx front/curve/src/pages/Tutor/turnController.ts front/curve/src/pages/Tutor/components/TeachingCards.tsx front/curve/src/pages/Tutor/TutorPage.tsx
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 15 entry tracking"
```
