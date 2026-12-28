# 10 · پیش‌نویس محلی و ادامهٔ دقیق یک درخواست

Status: ready-for-agent

پیش‌نیازها — ندارد

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `front/curve/src/shared/entry/intent.ts`، `front/curve/src/shared/entry/EntryProvider.tsx`، `front/curve/test/entry-intent.test.ts`
- تغییر — `front/curve/src/app/providers.tsx`، `front/curve/src/shared/context/AuthProvider.tsx`، `front/curve/src/pages/Tutor/useTutorImage.ts`
- آزمون بازگشت — `front/curve/test/voice-input.test.ts`، `front/curve/test/primary.test.ts`

## قرارداد ورودی و خروجی

EntryIntent = send | navigate | signin | record طبق برنامه. createEntryStore() با prepare(intent: EntryIntent):void، cancelGate():void، take(ownerId:string):EntryIntent|null و clear():void. useEntry() درون AuthProvider.

## مراحل تحویل

- [ ] در `front/curve/test/entry-intent.test.ts` آزمون `cancel_then_single_take` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```ts
assert.equal(upload.calls.length, 0)
assert.equal(store.take("a")?.kind, "send")
assert.equal(store.take("a"), null)
assert.equal(afterLogout.take("b"), null)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/entry-intent.test.ts
```

- [ ] انتخاب مهمان فقط File و URL موقت را در حافظهٔ Provider نگه دارد. آن را به useTutorImage.upload فعلی نده. نیت ارسال شناسهٔ ثابت بگیرد. لغو فقط اجرای خودکار را لغو کند. ارسال مجدد صریح، فایل را بازیابی کند. ورود از هدر نباید متن آماده را بفرستد.

- [ ] برای دوبار mount، پاسخ دیررس، انقضا، خروج عمدی و ورود با حساب دیگر تست بگذار. take هم‌زمان و تک‌مصرف، فایل تا تحویل یا حذف در مالکیت یک کنترلر، آزادسازی URL و لغو درخواست با AbortController. در تعویض حساب پاک شود و در ورود مجدد همان حساب پس از ۴۰۱ فقط با اعتبارسنجی مقصد برگردد. برای پیش‌نویس خصوصی از storage مشترک استفاده نکن.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است. پس از تست ماژول، build را برای بررسی نوع‌ها اجرا کن.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/entry-intent.test.ts test/voice-input.test.ts test/primary.test.ts
rtk pnpm --dir front/curve run build
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- front/curve/src/shared/entry/intent.ts front/curve/src/shared/entry/EntryProvider.tsx front/curve/test/entry-intent.test.ts front/curve/src/app/providers.tsx front/curve/src/shared/context/AuthProvider.tsx front/curve/src/pages/Tutor/useTutorImage.ts
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 10 guest intent"
```
