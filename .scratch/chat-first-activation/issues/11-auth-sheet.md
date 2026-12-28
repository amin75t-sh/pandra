# 11 · پنجرهٔ ورود، پروفایل و خبرم کن

Status: ready-for-agent

پیش‌نیازها — [01](01-grade-access.md)، [10](10-guest-intent.md)

[برنامه و قراردادهای مشترک](../../../docs/superpowers/plans/2026-12-28-chat-first-activation.md) · [سند طراحی](../../../docs/superpowers/specs/2026-12-28-chat-first-activation-design.md) · [محصول](../PRD.md)

## فایل‌ها

- ایجاد — `front/curve/src/shared/entry/AuthSheet.tsx`، `front/curve/src/shared/entry/authFlow.ts`، `front/curve/src/pages/CompleteProfile/ProfileForm.tsx`، `front/curve/test/auth-flow.test.ts`
- تغییر — `front/curve/src/shared/api/authApi.ts`، `front/curve/src/shared/primary.ts`، `front/curve/src/pages/Phone/PhonePage.tsx`، `front/curve/src/pages/Otp/OtpPage.tsx`، `front/curve/src/pages/CompleteProfile/CompleteProfilePage.tsx`، `front/curve/src/app/providers.tsx`، `front/curve/src/shared/context/AuthProvider.tsx`
- آزمون بازگشت — `front/curve/test/primary.test.ts`، `front/curve/test/activation-b2.test.ts`

## قرارداد ورودی و خروجی

requestOtp, verifyOtp, saveSession, updateMe, fetchCapabilities + registerGradeInterest(grade:number):Promise<{registered:boolean}>. nextGate(auth: GateAuth): "phone"|"otp"|"profile"|"ready"|"checking" و AuthSheet(): ReactElement|null.

## مراحل تحویل

- [ ] در `front/curve/test/auth-flow.test.ts` آزمون `otp_retry_waitlist_and_returning_account` را با دادهٔ ساختگی بنویس. انتظارهای زیر را به رفتار واقعی وصل کن.

```ts
assert.deepEqual(newUserSteps, ["phone","otp","profile","ready"])
assert.equal(nextGate(knownComplete), "ready")
assert.equal(waitlistSends + duplicateClaims, 0)
```

- [ ] از ریشهٔ web-pwa اجرا کن. پیش از پیاده‌سازی باید به علت نبود قرارداد جدید یا نقض همین انتظارها شکست بخورد.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/auth-flow.test.ts
```

- [ ] از منطق فرم‌های قبلی استفاده کن. نام الزامی، تمام ۱۲ پایه، رشتهٔ اجباری فقط برای ۱۰ تا ۱۲، field=null در دبستان. مقادیر فارسی پذیرفته‌شدهٔ updateMe و cache policy را نگه دار. retry خطای شبکه با «خبرم کن» متفاوت باشد. سطح را حذف و کد معرف اختیاری، ادعای دعوت قبل از تکمیل پروفایل و پاک‌سازی پس از موفقیت را حفظ کن.

- [ ] در hydration یا خطای fetchMe دسترسی را باز نکن. تغییر شماره، کد نامعتبر، ارسال مجدد، بستن پنجره و بازگشت از علاقه‌مندی را تست کن. فقط حساب کامل با شناسهٔ تأییدشده آمادهٔ ادامه است. خطای فرم موجب از دست دادن File نشود. کاوش DOM و تمرکز صفحه‌کلید را در آزمون مرورگر نهایی تکرار کن.

- [ ] آزمون‌های زیر را اجرا کن. نتیجهٔ مورد انتظار، عبور آزمون جدید و نبود شکست در مسیرهای قبلی است. پس از تست ماژول، build را برای بررسی نوع‌ها اجرا کن.

```bash
rtk pnpm --dir front/curve exec node --import ./test/register.mjs --test test/auth-flow.test.ts test/primary.test.ts test/activation-b2.test.ts
rtk pnpm --dir front/curve run build
```

- [ ] تغییرات همین کار را بازبینی کن. فقط فایل‌های مرتبط را ثبت کن و شناسهٔ کامیت و نتیجهٔ آزمون را در گزارش تحویل بیاور.

```bash
rtk git diff --check
rtk git add -- front/curve/src/shared/entry/AuthSheet.tsx front/curve/src/shared/entry/authFlow.ts front/curve/src/pages/CompleteProfile/ProfileForm.tsx front/curve/test/auth-flow.test.ts front/curve/src/shared/api/authApi.ts front/curve/src/shared/primary.ts front/curve/src/pages/Phone/PhonePage.tsx front/curve/src/pages/Otp/OtpPage.tsx front/curve/src/pages/CompleteProfile/CompleteProfilePage.tsx front/curve/src/app/providers.tsx front/curve/src/shared/context/AuthProvider.tsx
rtk git diff --cached --stat
rtk git commit -m "feat(chat-first): 11 auth sheet"
```
