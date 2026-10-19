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
import type { BillingMe, FeatureState, Plan } from './billingApi.ts'

/** The feature key the profile row surfaces usage for. Mirrors
 * `TUTOR_MESSAGE` in `backend/app/services/billing/features.py` — an
 * identifier for which row of `GET /billing/me` to read, not a tunable value,
 * so it stays a literal here the same way `ApiError` codes do in `client.ts`. */
export const TUTOR_MESSAGE_FEATURE_KEY = 'tutor.message'

/** Rials per toman. Prices travel in rials; people read and pay in toman. */
const RIALS_PER_TOMAN = 10

/** A rial amount shown in toman: `12500000` -> «۱,۲۵۰,۰۰۰ تومان». */
export function formatToman(rials: number): string {
  const toman = Math.round(rials / RIALS_PER_TOMAN)
  return `${toFa(toman.toLocaleString('en-US'))} تومان`
}

/** A bamboo pack bought in the store app has landed: the balance grew past
 *  what it was when the purchase started. Unlike a plan, nothing else about
 *  the learner changes, so the balance is the only signal. */
export function bambooArrived(before: number, me: { credits?: { balance: number } }): boolean {
  return (me.credits?.balance ?? 0) > before
}

/** `50` -> «۵۰ بامبو». Bamboo is the learner-facing name for credits. */
export function formatBamboo(amount: number): string {
  return `${toFa(amount.toLocaleString('en-US'))} بامبو`
}

/** The upgrade sheet's bamboo line, or `null` when bamboo can't pass this
 *  wall (no price, or a subscriber's 402, which carries no bamboo fields). */
export function bambooOfferLine(wall: { credit_price?: number | null; credit_balance?: number }): string | null {
  if (typeof wall.credit_price !== 'number') return null
  return `این کار ${formatBamboo(wall.credit_price)} است؛ موجودی شما ${formatBamboo(wall.credit_balance ?? 0)}.`
}

/** Packs that would actually get the learner past this wall: the feature is
 *  sold for bamboo and the pack plus the current balance covers one use. */
export function packsThatHelp<P extends { credits: number }>(
  packs: P[],
  wall: { credit_price?: number | null; credit_balance?: number },
): P[] {
  const price = wall.credit_price
  if (typeof price !== 'number') return []
  const balance = wall.credit_balance ?? 0
  return packs.filter((p) => balance + p.credits >= price)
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
export function featureUsageLine(
  feature: FeatureState | undefined,
  bambooOnSale = true,
): string {
  if (!feature) return ''
  if (feature.locked) {
    return bambooOnSale && typeof feature.credit_price === 'number'
      ? `${feature.label_fa}: با ${formatBamboo(feature.credit_price)}`
      : `${feature.label_fa}: در پلن شما نیست`
  }
  const parts = [scopeLabel(feature.daily, 'امروز'), scopeLabel(feature.monthly, 'این ماه')].filter(
    (p): p is string => p !== null,
  )
  return parts.length ? `${feature.label_fa}: ${parts.join('، ')}` : feature.label_fa
}

/** The tutor allowance as a sentence about what is *left*, not a used/limit
 * pair: «امروز ۷ سؤال دیگر می‌توانی بپرسی». `null` when unknown. */
export function tutorAllowanceLine(feature: FeatureState | undefined): string | null {
  if (!feature || feature.locked) return null
  const left = (s?: { limit: number | null; used: number }) =>
    s && s.limit != null ? Math.max(0, s.limit - s.used) : null
  const today = left(feature.daily)
  const month = left(feature.monthly)
  if (today == null && month == null) return 'سؤال از پاندرابات: نامحدود'
  const nowLeft = Math.min(today ?? Infinity, month ?? Infinity)
  if (nowLeft <= 0) {
    const bamboo = typeof feature.credit_price === 'number' ? '، یا با بامبو ادامه بده' : ''
    return month === 0
      ? `سؤال‌های این ماهت تمام شد${bamboo}.`
      : `سؤال‌های امروزت تمام شد؛ فردا دوباره می‌توانی بپرسی${bamboo}.`
  }
  return `امروز ${toFa(nowLeft)} سؤال دیگر از پاندرابات می‌توانی بپرسی.`
}

/** The plan card's allowance line. None on a bamboo plan (free included):
 *  there the balance is the allowance, and an uncapped gate would otherwise
 *  read «نامحدود». */
export function planCardAllowanceLine(me: Pick<BillingMe, 'plan' | 'features'>): string | null {
  if (me.plan.period_credits != null) return null
  return tutorAllowanceLine(me.features[TUTOR_MESSAGE_FEATURE_KEY])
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
 * The store-payment button and its hint, naming the store the app came from.
 * Each store rejects an app that sends its buyers to a rival, so the Myket
 * build must never say «بازار». Anything that is not `myket` is Bazaar, the
 * same default `billingChannel()` falls back to.
 */
export function storePaymentCopy(channel: string): { button: string; hint: string } {
  if (channel === 'myket') {
    return {
      button: 'پرداخت با مایکت',
      hint: 'صفحهٔ پرداخت مایکت باز می‌شود؛ بعد از خرید به همین‌جا برمی‌گردید.',
    }
  }
  return {
    button: 'پرداخت با کافه‌بازار',
    hint: 'صفحهٔ پرداخت بازار باز می‌شود؛ بعد از خرید به همین‌جا برمی‌گردید.',
  }
}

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
 *
 * `credits`: a bamboo order's size, from the callback's `?credits=`.
 */
export function paymentCallbackCopy(
  status: string | null,
  credits?: number | null,
): { tone: PaymentCallbackTone; title: string; body: string } {
  if (status === 'paid') {
    return {
      tone: 'success',
      title: 'پرداخت با موفقیت انجام شد',
      body: credits
        ? `${formatBamboo(credits)} به حساب شما اضافه شد.`
        : 'پلن شما فعال شد. می‌توانید از امکانات جدید استفاده کنید.',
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
export function upgradeSheetCopy(
  detail: { code?: string; scope?: string; message?: string; plan_message?: string },
  bambooOnSale = false,
): {
  title: string
  body: string
} {
  const title = detail.code === 'PLAN_REQUIRED' ? 'این قابلیت در پلن شما نیست'
    // Running out of bamboo is a QUOTA_EXCEEDED with scope `credits`.
    : detail.scope === 'credits' ? 'بامبو تمام شد'
    : 'سهمیه تمام شد'
  // `message` offers bamboo; unless a pack is actually on the sheet, the
  // plain-plan text (when the backend sent one) is the honest body.
  const body = bambooOnSale ? detail.message : (detail.plan_message ?? detail.message)
  return { title, body: body ?? '' }
}

/** One row of a paywall's feature checklist. */
export interface PlanFeatureLine {
  key: string
  label: string
  /** The plan's own caps, e.g. «روزانه ۱۰۰، ماهانه ۲,۰۰۰»; with none, «نامحدود»
   *  on a quota plan and empty on a bamboo plan. */
  detail: string
}

function capsDetail(caps: { daily?: number | null; monthly?: number | null } | null | undefined): string {
  const parts: string[] = []
  if (caps?.daily != null) parts.push(`روزانه ${toFa(caps.daily.toLocaleString('en-US'))}`)
  if (caps?.monthly != null) parts.push(`ماهانه ${toFa(caps.monthly.toLocaleString('en-US'))}`)
  // «،» rather than «·», which next to Persian digits reads as a zero.
  return parts.join('، ')
}

/**
 * What a plan includes, as checklist rows. Only the features the plan lists —
 * an absent key is a hard lock, so it is simply not offered — each with its
 * caps. A missing or `null` cap reads «نامحدود» on a quota plan; on a bamboo
 * plan (`bamboo`), where every use is paid in bamboo, it is no cap at all and
 * the row is the label alone. Labels come from `GET /billing/me` (`labels`:
 * feature key -> `label_fa`); a key the backend sent no label for is skipped
 * rather than shown raw. `first` — the feature the learner just ran into —
 * leads the list.
 */
export function planFeatureLines(
  limits: Record<string, { daily?: number | null; monthly?: number | null } | null>,
  labels: Record<string, string>,
  first?: string,
  { bamboo = false }: { bamboo?: boolean } = {},
): PlanFeatureLine[] {
  const lines = Object.keys(limits)
    .filter((key) => labels[key])
    .map((key) => ({ key, label: labels[key], detail: capsDetail(limits[key]) || (bamboo ? '' : 'نامحدود') }))
  return lines.sort((a, b) => Number(b.key === first) - Number(a.key === first))
}

/** What the learner has *now* for a feature, to set against a plan's row:
 * «الان: روزانه ۱۰», «الان: ندارد»; `null` when it is already unlimited. */
export function currentCapLabel(feature: FeatureState | undefined): string | null {
  if (!feature) return null
  if (feature.locked) return 'الان: ندارد'
  if (feature.daily?.limit != null) return `الان: روزانه ${toFa(feature.daily.limit)}`
  if (feature.monthly?.limit != null) return `الان: ماهانه ${toFa(feature.monthly.limit)}`
  return null
}

/** What one bamboo buys, from the learner's own prices: «سؤال از پاندرابات:
 * ۱ بامبو». Only features sold for bamboo (a subscriber gets none). */
export function bambooUseLines(features: Record<string, FeatureState>): { key: string; text: string }[] {
  return Object.entries(features)
    .filter(([, f]) => typeof f.credit_price === 'number')
    .sort(([, a], [, b]) => (a.credit_price ?? 0) - (b.credit_price ?? 0))
    .map(([key, f]) => ({ key, text: `${f.label_fa}: ${formatBamboo(f.credit_price ?? 0)}` }))
}

/** A pack's price per bamboo, rounded to a whole toman: «هر بامبو ۹,۰۰۰ تومان». */
export function packUnitPriceLabel(pack: { price_rials: number; credits: number }): string | null {
  if (pack.credits <= 0) return null
  return `هر بامبو ${formatToman(Math.round(pack.price_rials / pack.credits / 10) * 10)}`
}

/** The pack with the lowest price per bamboo, when there is a real choice. */
export function bestValuePackId(packs: { id: string; price_rials: number; credits: number }[]): string | null {
  const priced = packs.filter((p) => p.credits > 0)
  if (priced.length < 2) return null
  return priced.reduce((best, p) => (p.price_rials / p.credits < best.price_rials / best.credits ? p : best)).id
}

/** Plans shorter than this are not restated as a monthly price. */
const MONTH_DAYS = 30

/** A per-month figure is rounded to this many rials (100 toman), so a yearly
 * plan reads «ماهی ۶۶,۶۰۰ تومان» rather than «۶۶,۵۷۵». */
const MONTHLY_ROUNDING_RIALS = 1000

/** `3_000_000` for 90 days -> «ماهی ۱۰۰,۰۰۰ تومان»; `null` for a plan of a
 * month or less, where the price already is the monthly price. */
export function planMonthlyPriceLabel(plan: { price_rials: number; duration_days: number }): string | null {
  if (plan.duration_days <= MONTH_DAYS + 1) return null
  const monthly = (plan.price_rials / plan.duration_days) * MONTH_DAYS
  return `ماهی ${formatToman(Math.round(monthly / MONTHLY_ROUNDING_RIALS) * MONTHLY_ROUNDING_RIALS)}`
}

/** Below this a «صرفه‌جویی» badge is noise, not a reason to pick a plan. */
const MIN_SAVING_PERCENT = 5

interface PricedPlan {
  price_rials: number
  duration_days: number
  limits: Record<string, unknown>
}

/** Order-independent identity of what a plan includes. */
function limitsKey(limits: Record<string, unknown>): string {
  return JSON.stringify(Object.keys(limits).sort().map((k) => [k, limits[k]]))
}

/**
 * «۲۰٪ صرفه‌جویی» for a plan that costs less per day than the dearest plan
 * offering exactly the same features, or `null`. Only the same product at a
 * different length is comparable — a cheaper plan that includes less is not
 * a saving. Compared per day because the lengths differ; nothing is badged
 * when every such plan has the same daily price.
 */
export function planSavingLabel(plan: PricedPlan, plans: PricedPlan[]): string | null {
  const perDay = (p: PricedPlan) => (p.duration_days > 0 ? p.price_rials / p.duration_days : 0)
  const same = limitsKey(plan.limits)
  const dearest = Math.max(0, ...plans.filter((p) => limitsKey(p.limits) === same).map(perDay))
  if (dearest <= 0 || perDay(plan) <= 0) return null
  const percent = Math.round((1 - perDay(plan) / dearest) * 100)
  return percent >= MIN_SAVING_PERCENT ? `${toFa(percent)}٪ صرفه‌جویی` : null
}

/**
 * The plans that would actually lift the wall the learner just hit, so the
 * paywall never sells one that leaves them where they are. `PLAN_REQUIRED`:
 * plans that include the feature at all. `QUOTA_EXCEEDED`: plans whose cap
 * for the spent window is higher than the one they ran out of, or absent /
 * `null` (unlimited). With no feature to go on, every plan is kept.
 */
export function plansThatHelp<P extends { limits: Record<string, { daily?: number | null; monthly?: number | null } | null> }>(
  plans: P[],
  wall: { code?: string; feature?: string; scope?: 'daily' | 'monthly' | 'credits'; limit?: number | null },
): P[] {
  const { feature } = wall
  if (!feature) return plans
  return plans.filter((plan) => {
    if (!(feature in plan.limits)) return false
    if (wall.code !== 'QUOTA_EXCEEDED' || !wall.scope || wall.scope === 'credits' || wall.limit == null) return true
    const cap = plan.limits[feature]?.[wall.scope]
    return cap == null || cap > wall.limit
  })
}

/** A six-month plan runs this many days; every other length is "monthly". */
const SIX_MONTH_DAYS = 180

/** Plans split by billing period, each list in the order given. */
export function splitByPeriod(plans: Plan[]): { monthly: Plan[]; sixMonth: Plan[] } {
  return {
    monthly: plans.filter((p) => p.duration_days !== SIX_MONTH_DAYS),
    sixMonth: plans.filter((p) => p.duration_days === SIX_MONTH_DAYS),
  }
}

/** `pro_6m` -> `pro`: the plan key without its period suffix. */
export function planTier(p: Plan): string {
  return p.key.replace(/_(1m|6m)$/, '')
}

/** What the plan costs per 30 days, in whole rials. */
export function monthlyRials(p: Plan): number {
  return Math.round(p.price_rials / (p.duration_days / MONTH_DAYS))
}

/** Bamboo per 30 days, or `null` for a plan that states no bamboo. */
export function bambooPerMonth(p: Plan): number | null {
  if (p.period_credits == null) return null
  return Math.round(p.period_credits / (p.duration_days / MONTH_DAYS))
}

/**
 * The saving of a long plan against paying its own tier month by month:
 * the strike-through is six monthly prices, the percent is what is shaved off
 * it. `null` when the tier has no monthly plan or the long plan is no cheaper.
 */
export function honestDiscount(six: Plan, monthly: Plan[]): { percent: number; strikeRials: number } | null {
  const same = monthly.find((m) => planTier(m) === planTier(six))
  if (!same) return null
  const strikeRials = (six.duration_days / MONTH_DAYS) * same.price_rials
  const percent = Math.round((1 - six.price_rials / strikeRials) * 100)
  return percent > 0 ? { percent, strikeRials } : null
}

/** The wall's bamboo sentence for the sheet; empty when the 402 has no price. */
export function creditsWallLine(wall: { credit_price?: number | null; credit_balance?: number }): string {
  return bambooOfferLine(wall) ?? ''
}

/** Where the learner's bamboo comes from, one line per non-empty source. */
export function bambooBreakdownLines(c: BillingMe['credits']): string[] {
  if (!c) return []
  const lines: string[] = []
  if (c.plan && c.plan.amount > 0) {
    const until = planExpiryLabel(c.plan.expires_at)
    lines.push(`بامبوی پلن: ${formatBamboo(c.plan.amount)}${until ? ` (تا ${until})` : ''}`)
  }
  if (c.free) lines.push(`رایگان: ${formatBamboo(c.free)}`)
  if (c.purchased) lines.push(`خریداری‌شده: ${formatBamboo(c.purchased)}`)
  return lines
}

/**
 * Buying `target` would end the learner's current paid plan before its date:
 * the backend expires an active subscription on any purchase of a different
 * plan key, whatever either plan's bamboo or length. The same key is a
 * renewal (it adds time), and the free plan (no `ends_at`) has nothing paid
 * to lose. `current` is `GET /billing/me`'s `plan`, whose `key` is the
 * subscription's own snapshot — the key the backend compares.
 */
export function replacesPaidPlan(
  target: Plan,
  current: { key: string | null; ends_at: string | null },
  now: Date = new Date(),
): boolean {
  if (!current.ends_at || parseUtc(current.ends_at) <= now) return false
  return target.key !== current.key
}
