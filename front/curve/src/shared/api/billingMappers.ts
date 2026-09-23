/**
 * Pure mappers from the backend billing contract (`billingApi`'s three
 * routes — `getPlans`, `checkout`, `getMe`) to the strings Task 12's screens
 * render. Kept side-effect free so they can be checked deterministically (see
 * `scripts/api-mapping-check.ts`) without a browser.
 *
 * Nothing here invents a price, cap, plan name, or duration — every number
 * and label comes from a `Plan`/`FeatureState`/`PaymentRequiredDetail` the
 * backend sent. A plan authored in the admin panel that the frontend then
 * contradicts is not a modular plan.
 */
import { toFa } from '../../utils/faDigits.ts'
import { timeFa, parseUtc } from '../../utils/faDate.ts'
import type { FeatureState } from './billingApi.ts'

/** The feature key the profile row surfaces usage for. Mirrors
 * `TUTOR_MESSAGE` in `backend/app/services/billing/features.py` — an
 * identifier for which row of `GET /billing/me` to read, not a tunable value,
 * so it stays a literal here the same way `ApiError` codes do in `client.ts`. */
export const TUTOR_MESSAGE_FEATURE_KEY = 'tutor.message'

/** `12500000` -> `«۱۲٬۵۰۰٬۰۰۰ ریال»`. Grouped so a seven-digit Rial price is
 * actually readable. */
export function formatRials(rials: number): string {
  return `${toFa(rials.toLocaleString('en-US'))} ریال`
}

/** `30` -> `«۳۰ روزه»`. `0` (nothing purchasable ever has this) renders empty
 * rather than the nonsensical «۰ روزه». */
export function planDurationLabel(days: number): string {
  return days > 0 ? `${toFa(days)} روزه` : ''
}

/** One scope (`daily`/`monthly`) of a feature's standing -> a Persian phrase,
 * or `null` when the feature doesn't declare that scope at all (a plan may
 * cap only one of the two windows). */
function scopeLabel(
  scope: { limit: number | null; used: number } | undefined,
  periodFa: string,
): string | null {
  if (!scope) return null
  if (scope.limit == null) return `${periodFa}: نامحدود`
  return `${periodFa} ${toFa(scope.used)} از ${toFa(scope.limit)}`
}

/**
 * One line for the profile's plan row: the feature's own label plus its
 * daily/monthly standing. Three distinct renders on purpose — `locked`,
 * `limit: null` (unlimited), and a normal `{limit, used}` pair must never
 * collapse into the same text (see `FeatureState`'s doc comment).
 */
export function featureUsageLine(feature: FeatureState | undefined): string {
  if (!feature) return ''
  if (feature.locked) return `${feature.label_fa}: در پلن شما نیست`
  const parts = [scopeLabel(feature.daily, 'امروز'), scopeLabel(feature.monthly, 'این ماه')].filter(
    (p): p is string => p !== null,
  )
  return parts.length ? `${feature.label_fa}: ${parts.join(' · ')}` : feature.label_fa
}

/** A subscription's `ends_at` -> a Persian calendar date, or `null` for a
 * plan that never expires (the free plan, or no active subscription). */
export function planExpiryLabel(endsAt: string | null): string | null {
  if (!endsAt) return null
  return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
    day: 'numeric', month: 'long', year: 'numeric', timeZone: 'Asia/Tehran',
  }).format(parseUtc(endsAt))
}

/**
 * A quota's `resets_at` -> «امروز ساعت ۲۰:۰۰», «فردا ساعت ۰۰:۰۰», or a
 * Persian calendar date further out. `null` when there's nothing to show
 * (no timestamp, e.g. `PLAN_REQUIRED`, which never carries one).
 */
export function resetsAtLabel(resetsAt: string | null | undefined, now: Date = new Date()): string | null {
  if (!resetsAt) return null
  const then = parseUtc(resetsAt)
  const dayKey = (d: Date) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Tehran' }).format(d)
  const today = dayKey(now)
  const tomorrow = dayKey(new Date(now.getTime() + 86_400_000))
  const thenDay = dayKey(then)
  if (thenDay === today) return `امروز ساعت ${timeFa(resetsAt)}`
  if (thenDay === tomorrow) return `فردا ساعت ${timeFa(resetsAt)}`
  return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
    day: 'numeric', month: 'long', timeZone: 'Asia/Tehran',
  }).format(then)
}

export type PaymentCallbackTone = 'success' | 'failure' | 'pending'

/**
 * Copy for `CallbackPage`'s `?status=` query param. `BillingService.
 * handle_callback` writes exactly two terminal values to `payment.status` —
 * `"paid"` and `"failed"` — but a Zarinpal transport failure inside
 * `verify()` (timeout, network error, unparsable JSON) leaves the row at its
 * starting `"pending"` *on purpose*: "we don't know yet" is the only honest
 * read when the charge may already have gone through on the gateway's side
 * (see `ZarinpalGateway.verify`'s docstring). Reading anything other than
 * `"paid"` as a flat failure would tell an already-charged learner to pay
 * again — so `"pending"` (and any other/missing value) gets its own,
 * non-committal copy rather than collapsing into `"failure"`.
 */
export function paymentCallbackCopy(
  status: string | null,
): { tone: PaymentCallbackTone; title: string; body: string } {
  if (status === 'paid') {
    return {
      tone: 'success',
      title: 'پرداخت با موفقیت انجام شد',
      body: 'پلن شما فعال شد. می‌توانید از امکانات جدید استفاده کنید.',
    }
  }
  if (status === 'failed') {
    return {
      tone: 'failure',
      title: 'پرداخت ناموفق بود',
      body: 'پرداخت انجام نشد یا لغو شد. می‌توانید دوباره از صفحهٔ پلن‌ها تلاش کنید.',
    }
  }
  return {
    tone: 'pending',
    title: 'نتیجهٔ پرداخت هنوز قطعی نیست',
    body: 'تأیید پرداخت با درگاه کامل نشد. اگر مبلغ کسر شده باشد، پلن شما به‌محض تأیید فعال می‌شود — چند دقیقه دیگر دوباره سر بزنید.',
  }
}

/** The mock gateway's own return URL — `MockGateway.verify` (backend) reads
 * exactly `result` and `ref` off the query string, so this is the one place
 * that has to match those two key names precisely. `MockPayPage`'s two
 * buttons both go through this rather than building the string inline. */
export function mockPayReturnUrl(callback: string, ref: string, result: 'ok' | 'cancel'): string {
  return `${callback}?result=${result}&ref=${encodeURIComponent(ref)}`
}

/** Title/body for the upgrade sheet, branched on `PAYMENT_REQUIRED_EVENT`'s
 * `code` — per Task 11's handoff note, `scope`/`limit`/`used`/`resets_at`
 * are only populated for `QUOTA_EXCEEDED`, so this branches on `code` first
 * and only ever reads the backend's own `message` for the body, never
 * reconstructing one from those fields. */
export function upgradeSheetCopy(detail: { code?: string; message?: string }): {
  title: string
  body: string
} {
  const title = detail.code === 'PLAN_REQUIRED' ? 'این قابلیت در پلن شما نیست' : 'سهمیه تمام شد'
  return { title, body: detail.message ?? '' }
}
