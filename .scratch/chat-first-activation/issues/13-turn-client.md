# 13 · ارسال از خانه و ادامه در همان چت

Status: ready-for-agent

پیش‌نیازها — [09](09-turn-api.md)، [12](12-home-navigation.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `front/curve/src/pages/Tutor/turnController.ts`، `front/curve/src/shared/api/turnApi.ts`، `front/curve/test/turn-client.test.ts`
- تغییر — `front/curve/src/shared/api/tutorApi.ts`، `front/curve/src/pages/Tutor/TutorPage.tsx`، `front/curve/src/pages/Tutor/useTutorImage.ts`، `front/curve/src/pages/Tutor/components/TutorComposer.tsx`، `front/curve/src/pages/Tutor/components/TutorHistorySheet.tsx`، `front/curve/src/pages/Home/ChatLanding.tsx`، `front/curve/src/shared/entry/EntryProvider.tsx`
- آزمون بازگشت — `front/curve/test/voice-input.test.ts`، `front/curve/test/primary.test.ts`

## قرارداد ورودی و خروجی

submitTurn(req: TurnRequest, signal: AbortSignal): Promise<TurnResult>، readTurn(id:string): Promise<TurnResult> و changeSubject(sessionId:string, subject:string, expectedRevision:number):Promise<ChatSession>. یک کنترلر ارسال در مالکیت EntryProvider، با transport قابل جایگزینی در تست.

## مراحل تحویل

- [ ] در `front/curve/test/turn-client.test.ts` آزمون `resume_after_otp_and_lost_response` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```ts
assert.deepEqual(calls, ["upload","turn","status"])
assert.equal(sessionId, replay.session.id)
assert.equal(repeatedMediaUploads + implicitSessionCreates, 0)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/turn-client.test.ts
```

- [ ] پس از take، برای هر File فقط یک uploadTutorImage و برای صدا همان رونویسی و uploadTutorVoice را استفاده کن. دستور شروع از خانه یا چت جدید session_id ندارد. برای ادامه، شناسه و نسخه را بفرست. تاریخچهٔ قبلی از لینک معتبر باز شود. پاسخ دیررس پس از خروج از چت به چت جدید نچسبد. گزینهٔ درس هدر از عمل «گفت‌وگوی جدید» جدا باشد.

- [ ] برای انتخاب دستی، مغایرت، لغو و بازگشت از خطا، متن و پیش‌نمایش حفظ شوند. در timeout یا خطای اتصال ابتدا با همان شناسه وضعیت را بخوان. پاسخ قطعی را دوباره نفرست. برای هر ۴۰۲ فقط یک پنجرهٔ پرداخت، برای ۴۰۱ ورود مجدد و برای تصویر ناخوانا امکان جایگزینی بده. کلاینت جدید روی سرور قدیمی خطای سازگاری روشن بدهد و پیام را خودکار به قرارداد دیگر تکرار نکند.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است. پس از تست ماژول، build را برای بررسی نوع‌ها اجرا کن.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/turn-client.test.ts test/voice-input.test.ts test/primary.test.ts
rtk pnpm --dir front/curve run build
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- front/curve/src/pages/Tutor/turnController.ts front/curve/src/shared/api/turnApi.ts front/curve/test/turn-client.test.ts front/curve/src/shared/api/tutorApi.ts front/curve/src/pages/Tutor/TutorPage.tsx front/curve/src/pages/Tutor/useTutorImage.ts front/curve/src/pages/Tutor/components/TutorComposer.tsx front/curve/src/pages/Tutor/components/TutorHistorySheet.tsx front/curve/src/pages/Home/ChatLanding.tsx front/curve/src/shared/entry/EntryProvider.tsx
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 13 turn client"
```
