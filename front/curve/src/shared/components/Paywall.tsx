import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Dialog, OutlinedInput, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { DangerButton, PrimaryButton, SecondaryButton } from './Buttons'
import { useToast } from './Toast'
import { billingApi, isStoreChannel } from '../api/billingApi'
import type { BillingMe, CreditPack, DiscountValidation, FeatureState, Plan } from '../api/billingApi'
import { errorMessage } from '../api/client'
import { toFa } from '../../utils/faDigits'
import {
  ROADMAP_NODE_FEATURE_KEY,
  TUTOR_IMAGE_FEATURE_KEY,
  TUTOR_MESSAGE_FEATURE_KEY,
  bambooPerMonth,
  bestValuePackId,
  crossSellPlan,
  discountPercent,
  formatBamboo,
  formatToman,
  honestDiscount,
  packUnitPriceLabel,
  planDurationLabel,
  planExtraLabels,
  planFeatureLines,
  planMonthlyPriceLabel,
  planPeriodLabel,
  planSavingLabel,
  planTier,
  planUnitPriceLabel,
  planUnlockLabels,
  replacesPaidPlan,
  splitByPeriod,
  storePaymentCopy,
  tomanAmount,
} from '../api/billingMappers'
import { usePlanPurchase } from '../hooks/usePlanPurchase'
import { AppIcon } from '../icons/AppIcon'
import bambooIcon from '../../assets/bamboo.svg'

export interface PaywallProps {
  plans: Plan[]
  /** Bamboo packs on offer. Empty or absent: none shown. */
  packs?: CreditPack[]
  /** The learner's bamboo balance: the footer states it after the purchase. */
  balance?: number
  /** Feature key -> Persian label, from `GET /billing/me`. */
  labels: Record<string, string>
  /** The learner's current standing per feature (`GET /billing/me`): what a
   *  plan unlocks, and what its bamboo buys, are read from it. */
  current?: Record<string, FeatureState>
  channel: string
  /** The learner's current plan (`GET /billing/me`'s `plan`): buying a
   *  different one ends it early, which is confirmed first. */
  currentPlan?: { key: string | null; ends_at: string | null } | null
  /** False when this channel has no working gateway: plans are shown, not sold. */
  canPay: boolean
  /** The feature the learner just ran into; it leads a plan's extras. */
  highlight?: string
  /** Whether this channel can honour a discount code at all (Bazaar, with the
   *  feature configured). The field stays hidden everywhere else. */
  dynamicDiscount?: boolean
  /** Rendered above the choice, inside the scrolling part. */
  header?: ReactNode
  onCredited: (plan: BillingMe['plan']) => void
  /** A bamboo pack bought in the store app landed; the new balance. */
  onBambooCredited?: (balance: number) => void
  onLegal: () => void
}

type Mode = 'plans' | 'packs'
type Period = 'monthly' | 'six'

/** One line under each tier name, keyed by the plan key without its period. */
const TIER_ROLE: Record<string, string> = {
  starter: 'برای مرور روزانه',
  pro: 'برای امتحان نهایی',
  max: 'برای تسلط کامل',
}

/**
 * The paywall body: subscriptions and bamboo packs as two tabs of one
 * single-choice list, and a footer that sums up the choice — what it is, the
 * balance after it, the price — over one call to action. Shared by the
 * upgrade sheet and the plans screen so the two can never offer the same
 * plans differently.
 *
 * Everything shown comes from the backend — titles, prices, durations,
 * bamboo and feature labels; per-bamboo prices, lesson counts and discounts
 * are arithmetic on those.
 *
 * Laid out as a column whose top part scrolls, so inside a height-capped
 * sheet the call to action stays in reach; on a page it simply flows.
 */
export function Paywall({
  plans, packs = [], balance, labels, current, channel, currentPlan = null, canPay, highlight, dynamicDiscount = false, header, onCredited, onBambooCredited, onLegal,
}: PaywallProps) {
  const { monthly, sixMonth } = splitByPeriod(plans)
  // Period tabs only when both lengths are on offer; else every plan shows.
  const hasPeriods = monthly.length > 0 && sixMonth.length > 0
  const hasModes = plans.length > 0 && packs.length > 0
  const bestPackId = bestValuePackId(packs)

  const [mode, setMode] = useState<Mode>(plans.length ? 'plans' : 'packs')
  const [period, setPeriod] = useState<Period>('monthly')
  const visiblePlans = !hasPeriods ? plans : period === 'six' ? sixMonth : monthly
  // One selection per tab, so a pack picked and then hidden by the tabs can
  // never be what the call to action buys.
  const [planId, setPlanId] = useState(() => {
    const list = hasPeriods ? monthly : plans
    return (list.find((p) => p.is_featured) ?? list[0])?.id
  })
  const [packId, setPackId] = useState(() => bestPackId ?? packs[0]?.id)
  const [confirmReplace, setConfirmReplace] = useState(false)
  const toast = useToast()
  const purchase = usePlanPurchase(channel,
    (plan) => {
      // A landed purchase spent the code (once per subscription); never
      // leave it applied to the next choice.
      clearCoupon()
      onCredited(plan)
    },
    (nowBalance) => {
      clearCoupon()
      onBambooCredited?.(nowBalance)
    })

  const selectedPlan = mode === 'plans' ? visiblePlans.find((p) => p.id === planId) ?? visiblePlans[0] : undefined
  const selectedPack = mode === 'packs' ? packs.find((k) => k.id === packId) ?? packs[0] : undefined
  const selectedId = selectedPack?.id ?? selectedPlan?.id
  const store = isStoreChannel(channel)
  const paymentCopy = storePaymentCopy(channel)
  const busy = purchase.buyingId !== null

  // The code is validated against one item; it is stored with that item's id
  // so a late answer for a choice the learner already left never prices this
  // one. A new choice starts over.
  const [couponInput, setCouponInput] = useState('')
  const [coupon, setCoupon] = useState<{ itemId: string; data: DiscountValidation } | null>(null)
  const [couponBusy, setCouponBusy] = useState(false)

  function clearCoupon() {
    setCoupon(null)
    setCouponInput('')
  }

  useEffect(() => {
    setCoupon(null)
    setCouponInput('')
  }, [selectedId])

  const couponResult = coupon && coupon.itemId === selectedId ? coupon.data : null
  const validCoupon = couponResult?.valid ? couponResult : null
  const invalidCoupon = couponResult && !couponResult.valid ? couponResult : null
  // The list price travels from the backend too; the final price is the one
  // validation answered with, never arithmetic done here.
  const listRials = (selectedPack ?? selectedPlan)?.price_rials ?? 0
  const finalRials = validCoupon ? validCoupon.final_price_rials : listRials
  const discounted = validCoupon != null && validCoupon.final_price_rials < listRials
  const percent = discounted ? discountPercent(listRials, validCoupon.final_price_rials) : null
  const showCoupon = dynamicDiscount && channel === 'bazaar' && !!selectedId && canPay
  const couponLocked = couponBusy || busy || purchase.pending !== null

  async function applyCoupon() {
    const code = couponInput.trim()
    const id = selectedId
    if (!code || !id) return
    const item = selectedPack ? { packId: selectedPack.id } : selectedPlan ? { planId: selectedPlan.id } : null
    if (!item) return
    setCouponBusy(true)
    try {
      const res = await billingApi.validateDiscount(code, item, channel)
      setCoupon({ itemId: id, data: res })
      if (res.valid) setCouponInput(res.code)
    } catch (e) {
      toast.show(errorMessage(e, 'اعمال کد تخفیف ناموفق بود.'))
    } finally {
      setCouponBusy(false)
    }
  }

  /** A store purchase waiting on another item is dropped once it is no
   *  longer the choice. */
  function settle(nextId: string | undefined) {
    if (purchase.pending && purchase.pending.itemId !== nextId) purchase.reset()
  }

  function pickPlan(id: string) {
    if (busy) return
    setPlanId(id)
    settle(id)
  }

  function pickPack(id: string) {
    if (busy) return
    setPackId(id)
    settle(id)
  }

  function switchMode(next: Mode) {
    if (next === mode || busy) return
    setMode(next)
    settle(next === 'packs'
      ? (packs.find((k) => k.id === packId) ?? packs[0])?.id
      : (visiblePlans.find((p) => p.id === planId) ?? visiblePlans[0])?.id)
  }

  function switchPeriod(next: Period) {
    if (next === period || busy) return
    setPeriod(next)
    // Keep the tier: «پیگیر» monthly becomes «پیگیر» six-month.
    const list = next === 'six' ? sixMonth : monthly
    const tier = selectedPlan ? planTier(selectedPlan) : null
    const target = list.find((p) => planTier(p) === tier) ?? list.find((p) => p.is_featured) ?? list[0]
    if (target) pickPlan(target.id)
  }

  function onContinue() {
    const code = validCoupon?.code
    if (selectedPack) void purchase.buyPack(selectedPack, code)
    else if (selectedPlan) {
      if (currentPlan && replacesPaidPlan(selectedPlan, currentPlan)) setConfirmReplace(true)
      else void purchase.buy(selectedPlan, code)
    }
  }

  const unlocks = planUnlockLabels(plans, current)
  const crossSell = mode === 'packs' ? crossSellPlan(hasPeriods ? monthly : plans, packs) : null
  // The gauge's scale: the largest bamboo on offer in this period, and the
  // largest pack for the packs tab.
  const maxBamboo = Math.max(0, ...visiblePlans.map((p) => bambooPerMonth(p) ?? 0))
  const maxPackCredits = Math.max(0, ...packs.map((p) => p.credits))
  // The best six-month saving, for the period copy.
  const maxSixSaving = hasPeriods
    ? sixMonth.reduce((max, p) => Math.max(max, honestDiscount(p, monthly)?.percent ?? 0), 0)
    : 0
  // What one bamboo buys, from the learner's own prices — the same numbers
  // `bambooWorthLabel` divides by, said in plain language.
  const unitPrices: [number | undefined, string][] = [
    [current?.[TUTOR_MESSAGE_FEATURE_KEY]?.credit_price ?? undefined, 'هر پرسش'],
    [current?.[TUTOR_IMAGE_FEATURE_KEY]?.credit_price ?? undefined, 'هر عکس'],
    [current?.[ROADMAP_NODE_FEATURE_KEY]?.credit_price ?? undefined, 'هر درس'],
  ]
  const pricedUnits = unitPrices
    .filter((entry): entry is [number, string] => typeof entry[0] === 'number' && entry[0] > 0)
    .map(([price, label]) => `${label} ${toFa(price)}`)
  const units = pricedUnits.length > 0 ? `${pricedUnits.join('، ')} بامبو` : null

  // The footer's summary of the choice.
  const gained = selectedPack ? selectedPack.credits : selectedPlan?.period_credits ?? null
  const summaryName = selectedPack
    ? selectedPack.title_fa
    : selectedPlan && `اشتراک ${selectedPlan.title_fa}${hasPeriods ? ` · ${planPeriodLabel(selectedPlan)}` : ''}`
  const summaryAfter = gained == null || gained <= 0 ? null
    : balance != null ? `موجودی بعد از خرید: ${formatBamboo(balance + gained)}`
    : `+${formatBamboo(gained)}`
  const ctaLabel = selectedPack ? `خرید ${selectedPack.title_fa}` : selectedPlan ? `خرید اشتراک ${selectedPlan.title_fa}` : 'ادامه'

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
      <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', overscrollBehavior: 'contain', px: '2px', pb: '4px' }}>
        {header}

        {hasModes && (
          <Segmented
            label="نوع خرید"
            value={mode}
            options={[['plans', 'اشتراک'], ['packs', 'فقط بامبو']]}
            onChange={switchMode}
            sx={{ mb: '16px' }}
          />
        )}

        {mode === 'plans' && plans.length > 0 && (
          <Box component="section" aria-label="اشتراک‌ها" sx={{ display: 'grid', gap: '10px' }}>
            {hasPeriods && (
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px' }}>
                <Typography sx={{ fontSize: 13, fontWeight: 700, color: tokens.fg }}>
                  دورهٔ پرداخت
                </Typography>
                <Segmented
                  small
                  label="دورهٔ پرداخت"
                  value={period}
                  options={[['monthly', 'ماهانه'], ['six', '۶ ماهه']]}
                  onChange={switchPeriod}
                />
              </Box>
            )}

            {(hasPeriods || bambooPerMonth(plans[0]) != null) && (
              <Typography sx={{ fontSize: 12, color: tokens.muted, lineHeight: 1.8 }}>
                {period === 'six' && hasPeriods ? 'بامبوی کل دوره یک‌جا شارژ می‌شود.' : 'هر ماه بامبو شارژ می‌شود.'}
                {hasPeriods && period !== 'six' && maxSixSaving > 0
                  ? ` با ۶ ماهه تا ${toFa(maxSixSaving)}٪ کمتر می‌پردازی.`
                  : ''}
              </Typography>
            )}

            <Box sx={{ mt: '5px', display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap' }}>
              <Typography sx={{ fontSize: 13, fontWeight: 700, color: tokens.fg }}>انتخاب پلن</Typography>
              {unlocks.length > 0 && (
                <Typography sx={{ fontSize: 11, color: tokens.faint }}>
                  {unlocks.join(' و ')} برای همه
                </Typography>
              )}
            </Box>

            <Box role="radiogroup" aria-label="انتخاب اشتراک" sx={{ display: 'grid', gap: '10px' }}>
              {visiblePlans.map((plan) => (
                <PlanOption
                  key={plan.id}
                  plan={plan}
                  plans={plans}
                  labels={labels}
                  highlight={highlight}
                  maxBamboo={maxBamboo}
                  selected={plan.id === selectedPlan?.id}
                  onSelect={() => pickPlan(plan.id)}
                />
              ))}
            </Box>

            {units && <BambooNote units={units} />}
          </Box>
        )}

        {mode === 'packs' && packs.length > 0 && (
          <Box component="section" aria-label="خرید بامبو" sx={{ display: 'grid', gap: '10px' }}>
            <Typography sx={{ fontSize: 12, color: tokens.muted, lineHeight: 1.8 }}>
              بستهٔ بامبو یک‌بار خرید است؛ هر وقت خواستی خرجش می‌کنی.
            </Typography>

            <Box sx={{ mt: '5px', display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap' }}>
              <Typography sx={{ fontSize: 13, fontWeight: 700, color: tokens.fg }}>انتخاب بسته</Typography>
              <Typography sx={{ fontSize: 11, color: tokens.faint }}>برای پرسش، عکس و درس</Typography>
            </Box>

            <Box role="radiogroup" aria-label="انتخاب بستهٔ بامبو" sx={{ display: 'grid', gap: '10px' }}>
              {packs.map((pack) => (
                <PackOption
                  key={pack.id}
                  pack={pack}
                  maxCredits={maxPackCredits}
                  best={pack.id === bestPackId}
                  selected={pack.id === selectedPack?.id}
                  onSelect={() => pickPack(pack.id)}
                />
              ))}
            </Box>

            {units && <BambooNote units={units} />}

            {crossSell && (
              <Box sx={{ display: 'flex', alignItems: 'center', gap: '10px', bgcolor: tokens.accentPale, borderRadius: '14px', p: '10px 12px' }}>
                <Typography sx={{ flex: 1, fontSize: 12, lineHeight: 1.7, color: tokens.fg }}>
                  زیاد بامبو خرج می‌کنی؟ با اشتراک «{crossSell.title_fa}» {planUnitPriceLabel(crossSell)} درمیاد.
                </Typography>
                <SecondaryButton
                  fullWidth={false}
                  onClick={() => {
                    switchMode('plans')
                    if (hasPeriods) setPeriod('monthly')
                    pickPlan(crossSell.id)
                  }}
                  sx={{ flexShrink: 0, minHeight: 44, py: 0, px: '12px', fontSize: 12 }}
                >
                  دیدن اشتراک‌ها
                </SecondaryButton>
              </Box>
            )}
          </Box>
        )}
      </Box>

      {/* Sticky so on a long page the choice and its button stay in reach;
          in the sheet it already sits below the scrolling part. */}
      <Box
        sx={{
          position: 'sticky', bottom: 0, zIndex: 1, bgcolor: tokens.bg,
          pt: '12px', pb: '10px', mt: '4px', borderTop: `1px solid ${tokens.border}`,
          boxShadow: '0 -12px 30px -26px rgba(0, 0, 0, 0.35)',
          display: 'flex', flexDirection: 'column', gap: '9px',
        }}
      >
        {summaryName && (
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px' }}>
            <Box sx={{ minWidth: 0 }}>
              <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{summaryName}</Typography>
              {summaryAfter && <Typography sx={{ fontSize: 11.5, color: tokens.muted }}>{summaryAfter}</Typography>}
            </Box>
            <Box sx={{ display: 'grid', justifyItems: 'end', gap: '2px', flexShrink: 0 }}>
              <Box sx={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                <Typography sx={{ fontSize: 22, fontWeight: 900, color: tokens.fg, whiteSpace: 'nowrap', letterSpacing: '-0.02em' }}>
                  {formatToman(finalRials)}
                </Typography>
                {percent != null && percent > 0 && (
                  <Box
                    component="span"
                    sx={{
                      px: '7px', py: '0px', borderRadius: '8px', fontSize: 11, fontWeight: 700, lineHeight: 1.7,
                      bgcolor: tokens.successSoft, color: tokens.success, whiteSpace: 'nowrap',
                    }}
                  >
                    ٪{toFa(percent)} تخفیف
                  </Box>
                )}
              </Box>
              {discounted && (
                <Typography sx={{ fontSize: 12, color: tokens.muted, textDecoration: 'line-through', whiteSpace: 'nowrap' }}>
                  {formatToman(listRials)}
                </Typography>
              )}
              {selectedId && (
                <Typography sx={{ fontSize: 10.5, color: tokens.muted, whiteSpace: 'nowrap' }}>
                  {selectedPack
                    ? 'تومان'
                    : selectedPlan
                      ? planPeriodLabel(selectedPlan) === 'ماهانه'
                        ? 'تومان در ماه'
                        : `تومان · ${planPeriodLabel(selectedPlan)}`
                      : ''}
                </Typography>
              )}
            </Box>
          </Box>
        )}
        {discounted && selectedPlan && (
          <Typography sx={{ fontSize: 11.5, color: tokens.muted, lineHeight: 1.8 }}>
            تخفیف فقط روی اولین پرداخت اشتراک اعمال می‌شود؛ تمدید با قیمت کامل انجام می‌شود.
          </Typography>
        )}
        {showCoupon && (
          <Box component="section" aria-label="کد تخفیف" sx={{ display: 'grid', gap: '6px' }}>
            <Box sx={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
              <OutlinedInput
                size="small"
                placeholder="کد تخفیف"
                value={couponInput}
                onChange={(e) => {
                  const value = e.target.value
                  setCouponInput(value)
                  // An edited code no longer matches what was validated, so it
                  // must stop pricing the item until it is applied again.
                  if (couponResult && value.trim() !== couponResult.code) setCoupon(null)
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    void applyCoupon()
                  }
                }}
                disabled={couponLocked}
                inputProps={{ 'aria-label': 'کد تخفیف' }}
                sx={{ flex: 1, borderRadius: '14px', bgcolor: tokens.surface, fontSize: 13, minHeight: 44 }}
              />
              <SecondaryButton
                fullWidth={false}
                disabled={couponLocked || !couponInput.trim()}
                onClick={() => void applyCoupon()}
                sx={{ flexShrink: 0, minHeight: 44, py: 0, px: '16px', fontSize: 13 }}
              >
                {couponBusy ? 'در حال بررسی…' : 'اعمال'}
              </SecondaryButton>
            </Box>
            {validCoupon && (
              <Typography sx={{ fontSize: 12, color: tokens.success }}>
                کد «{validCoupon.code}» اعمال شد.
              </Typography>
            )}
            {invalidCoupon && (
              <Typography sx={{ fontSize: 12, color: tokens.warningText }}>
                {invalidCoupon.message || 'کد تخفیف معتبر نیست.'}
              </Typography>
            )}
          </Box>
        )}
        {!canPay ? (
          <Box
            sx={{
              display: 'flex', alignItems: 'flex-start', gap: '7px',
              p: '8px 10px', borderRadius: '11px',
              bgcolor: tokens.warningSoft, color: tokens.warningText,
            }}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" style={{ flex: 'none', marginTop: 2 }} aria-hidden="true">
              <circle cx="12" cy="12" r="9" />
              <path d="M12 11v5M12 8h.01" />
            </svg>
            <Typography sx={{ fontSize: 11.5, lineHeight: 1.8 }}>
              {channel === 'web'
                ? 'خرید از سایت به‌زودی فعال می‌شود؛ تا آن موقع از اپ پاندرابات در کافه‌بازار اشتراک بگیر.'
                : 'پرداخت از این نسخه در دسترس نیست.'}
            </Typography>
          </Box>
        ) : purchase.pending && purchase.pending.itemId === selectedId ? (
          <>
            <PrimaryButton href={purchase.pending.link}>{paymentCopy.button}</PrimaryButton>
            <Typography sx={{ fontSize: 11.5, color: tokens.muted, textAlign: 'center', lineHeight: 1.8 }}>
              {paymentCopy.hint}
            </Typography>
          </>
        ) : (
          <PrimaryButton disabled={busy || !selectedId} onClick={onContinue}>
            {busy ? (store ? 'در حال آماده‌سازی خرید…' : 'در حال انتقال به درگاه…') : ctaLabel}
          </PrimaryButton>
        )}
        <Box
          component="button"
          type="button"
          onClick={onLegal}
          sx={{
            alignSelf: 'center', border: 0, bgcolor: 'transparent', cursor: 'pointer',
            fontFamily: 'inherit', fontSize: 11.5, color: tokens.faint, p: '6px 10px',
            textDecoration: 'underline', textUnderlineOffset: '3px',
          }}
        >
          شرایط استفاده و حریم خصوصی
        </Box>
      </Box>

      <Dialog
        open={confirmReplace}
        onClose={() => setConfirmReplace(false)}
        slotProps={{ paper: { sx: { borderRadius: '22px', p: '24px 20px', maxWidth: 320, textAlign: 'center', bgcolor: tokens.bg } } }}
      >
        <Typography sx={{ mt: 0, mb: '18px', fontSize: 13, color: tokens.fg, lineHeight: 1.9 }}>
          با خرید این پلن، دسترسی‌های پلن فعلی‌ات از همین حالا تمام می‌شود. بامبوی پلن فعلی تا تاریخ خودش می‌ماند.
        </Typography>
        <Box sx={{ display: 'grid', gap: '8px' }}>
          <DangerButton
            onClick={() => {
              setConfirmReplace(false)
              if (selectedPlan) void purchase.buy(selectedPlan, validCoupon?.code)
            }}
          >
            ادامهٔ خرید
          </DangerButton>
          <SecondaryButton onClick={() => setConfirmReplace(false)}>انصراف</SecondaryButton>
        </Box>
      </Dialog>
    </Box>
  )
}

/** A tab strip: the whole-width one between plans and packs, or the small
 *  one between billing periods. */
function Segmented<T extends string>({
  label, value, options, onChange, small = false, sx,
}: {
  label: string
  value: T
  options: readonly (readonly [T, string])[]
  onChange: (next: T) => void
  small?: boolean
  sx?: object
}) {
  return (
    <Box
      role="tablist"
      aria-label={label}
      sx={{
        display: 'flex', gap: small ? '2px' : '4px', p: small ? '2px' : '4px', flexShrink: 0,
        borderRadius: small ? '10px' : '14px', bgcolor: tokens.surfaceSunk, ...sx,
      }}
    >
      {options.map(([id, text]) => (
        <Box
          key={id}
          component="button"
          type="button"
          role="tab"
          aria-selected={value === id}
          onClick={() => onChange(id)}
          sx={{
            flex: small ? 'none' : 1, minHeight: small ? 30 : 40, px: small ? '12px' : '12px',
            border: 0, borderRadius: small ? '8px' : '10px', cursor: 'pointer',
            fontFamily: 'inherit', fontSize: small ? 12 : 14, fontWeight: value === id ? 800 : 500,
            bgcolor: value === id ? tokens.surface : 'transparent',
            color: value === id ? tokens.fg : tokens.muted,
            boxShadow: value === id ? `0 1px 2px ${tokens.border}` : 'none',
            '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: '2px' },
          }}
        >
          {text}
        </Box>
      ))}
    </Box>
  )
}

/** The pass frame shared by plans and packs: a body of lines, a perforated
 *  price stub, and the radio. */
function ChoiceTicket({
  selected, onSelect, price, priceNote, children,
}: {
  selected: boolean
  onSelect: () => void
  price: string
  priceNote: string
  children: ReactNode
}) {
  return (
    <Box
      component="button"
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      sx={{
        position: 'relative',
        display: 'flex',
        width: '100%',
        minWidth: 0,
        p: 0,
        textAlign: 'start',
        fontFamily: 'inherit',
        color: tokens.fg,
        bgcolor: selected ? tokens.accentPale : tokens.surface,
        border: `1.5px solid ${selected ? tokens.accent : tokens.border}`,
        borderRadius: '18px',
        overflow: 'hidden',
        cursor: 'pointer',
        transition: 'border-color 140ms ease, background-color 140ms ease',
        '&:hover': { borderColor: selected ? tokens.accent : tokens.accentSoft },
        '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: 2 },
      }}
    >
      <Box sx={{ flex: 1, minWidth: 0, display: 'grid', alignContent: 'center', gap: '5px', p: '13px 15px' }}>
        {children}
      </Box>

      {/* The price stub: a perforation, the radio, and the amount. */}
      <Box
        sx={{
          position: 'relative', flex: 'none', width: 96,
          display: 'grid', placeContent: 'center', justifyItems: 'center', gap: '3px',
          p: '10px 6px',
          borderInlineStart: '1px dashed',
          borderInlineStartColor: selected ? 'rgba(255,255,255,0.28)' : tokens.borderStrong,
          bgcolor: selected ? tokens.accentStrong : tokens.surface,
          '&::before, &::after': {
            content: '""', position: 'absolute', insetInlineStart: '-7px',
            width: 12, height: 12, borderRadius: '50%', bgcolor: tokens.bg,
          },
          '&::before': { top: '-6px' },
          '&::after': { bottom: '-6px' },
        }}
      >
        <Box
          sx={{
            width: 20, height: 20, borderRadius: '50%', mb: '3px',
            display: 'grid', placeItems: 'center',
            border: '1.5px solid',
            borderColor: selected ? '#fff' : tokens.borderStrong,
            bgcolor: selected ? '#fff' : 'transparent',
            color: selected ? tokens.accentStrong : 'transparent',
          }}
        >
          {selected && <AppIcon name="check" sx={{ '& svg': { width: 12, height: 12 } }} />}
        </Box>
        <Typography
          component="span"
          sx={{
            fontSize: 15, fontWeight: 900, lineHeight: 1.3,
            fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap',
            color: selected ? '#fff' : tokens.fg,
          }}
        >
          {price}
        </Typography>
        <Typography
          component="span"
          sx={{
            fontSize: 9.5, fontWeight: 500, whiteSpace: 'nowrap',
            color: selected ? 'rgba(255,255,255,0.68)' : tokens.muted,
          }}
        >
          {priceNote}
        </Typography>
      </Box>
    </Box>
  )
}

/** What one bamboo buys, from the learner's own prices. */
function BambooNote({ units }: { units: string }) {
  return (
    <Box
      sx={{
        display: 'flex', alignItems: 'flex-start', gap: '9px',
        p: '10px 12px', borderRadius: '13px',
        bgcolor: tokens.accentPale, border: `1px solid ${tokens.border}`,
      }}
    >
      <Box
        aria-hidden="true"
        sx={{
          width: 28, height: 28, flexShrink: 0, borderRadius: '9px',
          bgcolor: tokens.surface, display: 'grid', placeItems: 'center',
        }}
      >
        <Box component="img" src={bambooIcon} alt="" sx={{ width: 18, height: 18 }} />
      </Box>
      <Typography sx={{ fontSize: 11.5, lineHeight: 1.8, color: tokens.muted }}>
        <Box component="b" sx={{ color: tokens.fg, fontWeight: 700 }}>بامبو چیه؟</Box>{' '}
        واحد مصرف پاندرابات است؛ با آن پرسش می‌پرسی، عکس می‌فرستی و درس باز می‌کنی. {units}.
      </Typography>
    </Box>
  )
}

function PlanOption({
  plan, plans, labels, highlight, maxBamboo, selected, onSelect,
}: {
  plan: Plan
  plans: Plan[]
  labels: Record<string, string>
  highlight?: string
  maxBamboo: number
  selected: boolean
  onSelect: () => void
}) {
  const bamboo = bambooPerMonth(plan)
  const badge = plan.is_featured ? { text: 'پیشنهاد ما', tone: 'accent' as const } : null

  if (bamboo == null) {
    // A legacy quota plan: its length, what it includes, its full price.
    const saving = plans.length > 1 ? planSavingLabel(plan, plans) : null
    const features = planFeatureLines(plan.limits, labels, highlight).map((f) => f.label).join('، ')
    return (
      <OptionCard
        selected={selected}
        onSelect={onSelect}
        title={plan.title_fa}
        badge={badge ?? (saving ? { text: saving, tone: 'accent' } : null)}
        lines={[
          [plan.duration_days > 0 ? planDurationLabel(plan.duration_days) : null, planMonthlyPriceLabel(plan)].filter(Boolean).join(' · ') || null,
          features || null,
        ]}
        price={tomanAmount(plan.price_rials)}
        priceNote="تومان"
      />
    )
  }

  const role = TIER_ROLE[planTier(plan)]
  const extras = planExtraLabels(plan, plans, labels, highlight)
  const unit = planUnitPriceLabel(plan)
  const long = plan.duration_days > 31
  // How this tier's bamboo compares with the largest on offer.
  const share = maxBamboo > 0 ? Math.max(4, Math.round((bamboo / maxBamboo) * 100)) : 0

  return (
    <ChoiceTicket
      selected={selected}
      onSelect={onSelect}
      price={tomanAmount(plan.price_rials)}
      priceNote={long ? `تومان · ${toFa(Math.round(plan.duration_days / 30))} ماه` : 'تومان در ماه'}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
        <Typography component="span" sx={{ fontSize: 16, fontWeight: 800, lineHeight: 1.4 }}>
          {plan.title_fa}
        </Typography>
        {role && (
          <Typography component="span" sx={{ fontSize: 11, fontWeight: 500, color: tokens.faint }}>
            {role}
          </Typography>
        )}
        {plan.is_featured && (
          <Box
            component="span"
            sx={{
              display: 'inline-flex', alignItems: 'center', gap: '3px',
              height: 20, px: '7px', borderRadius: '6px',
              bgcolor: tokens.warningSoft, color: tokens.warningText,
              fontSize: 10.5, fontWeight: 800, whiteSpace: 'nowrap',
            }}
          >
            <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.5 14.6 9l6.9.4-5.3 4.4 1.7 6.7L12 16.7 6.1 20.5l1.7-6.7L2.5 9.4 9.4 9z" /></svg>
            پیشنهاد ما
          </Box>
        )}
      </Box>

      <Box sx={{ display: 'flex', alignItems: 'center', gap: '5px', fontSize: 12.5, fontWeight: 700 }}>
        <Box component="img" src={bambooIcon} alt="" sx={{ width: 15, height: 15, flexShrink: 0 }} />
        {formatBamboo(bamboo)} در ماه
      </Box>

      <Box
        sx={{
          height: 5, borderRadius: '99px', overflow: 'hidden', my: '1px',
          bgcolor: selected ? tokens.accentSoft : tokens.surfaceSunk,
        }}
      >
        <Box sx={{ width: `${share}%`, height: '100%', borderRadius: '99px', bgcolor: selected ? tokens.accentStrong : tokens.accent }} />
      </Box>

      <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap', fontSize: 11.5, fontWeight: 500, color: tokens.muted }}>
        برای پرسش، عکس و درس
        {extras.length > 0 && (
          <Box
            component="span"
            sx={{
              display: 'inline-flex', alignItems: 'center', height: 18, px: '6px',
              borderRadius: '5px', bgcolor: tokens.warningSoft, color: tokens.warningText,
              fontSize: 10, fontWeight: 700,
            }}
          >
            + {extras.join('، ')}
          </Box>
        )}
      </Box>

      {unit && <Typography component="span" sx={{ fontSize: 11, color: tokens.faint }}>{unit}</Typography>}
    </ChoiceTicket>
  )
}

/** A bamboo pack as the same pass: its size, what it does not lose, and the
 *  price stub. Packs are one-off, so there is no monthly line. */
function PackOption({
  pack, maxCredits, best, selected, onSelect,
}: {
  pack: CreditPack
  maxCredits: number
  best: boolean
  selected: boolean
  onSelect: () => void
}) {
  const share = maxCredits > 0 ? Math.max(4, Math.round((pack.credits / maxCredits) * 100)) : 0
  const unit = packUnitPriceLabel(pack)
  return (
    <ChoiceTicket
      selected={selected}
      onSelect={onSelect}
      price={tomanAmount(pack.price_rials)}
      priceNote="تومان"
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
        <Typography component="span" sx={{ fontSize: 16, fontWeight: 800, lineHeight: 1.4 }}>
          {pack.title_fa}
        </Typography>
        {best && (
          <Box
            component="span"
            sx={{
              display: 'inline-flex', alignItems: 'center', gap: '3px',
              height: 20, px: '7px', borderRadius: '6px',
              bgcolor: tokens.warningSoft, color: tokens.warningText,
              fontSize: 10.5, fontWeight: 800, whiteSpace: 'nowrap',
            }}
          >
            <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.5 14.6 9l6.9.4-5.3 4.4 1.7 6.7L12 16.7 6.1 20.5l1.7-6.7L2.5 9.4 9.4 9z" /></svg>
            به‌صرفه‌تر
          </Box>
        )}
      </Box>

      <Typography component="span" sx={{ fontSize: 12.5, fontWeight: 700, color: tokens.fg }}>
        بدون تاریخ انقضا
      </Typography>

      <Box
        sx={{
          height: 5, borderRadius: '99px', overflow: 'hidden', my: '1px',
          bgcolor: selected ? tokens.accentSoft : tokens.surfaceSunk,
        }}
      >
        <Box sx={{ width: `${share}%`, height: '100%', borderRadius: '99px', bgcolor: selected ? tokens.accentStrong : tokens.accent }} />
      </Box>

      <Box sx={{ fontSize: 11.5, fontWeight: 500, color: tokens.muted }}>
        به موجودی‌ات اضافه می‌شود
      </Box>

      {unit && <Typography component="span" sx={{ fontSize: 11, color: tokens.faint }}>{unit}</Typography>}
    </ChoiceTicket>
  )
}

/** One choice in a radio group: marker, title with an optional badge, up to
 *  two lines under it, and the price at the end. */
function OptionCard({
  selected, onSelect, title, badge, lines, price, priceNote,
}: {
  selected: boolean
  onSelect: () => void
  title: string
  badge: { text: string; tone: 'accent' | 'warning' } | null
  lines: (string | null)[]
  price: string
  priceNote: string
}) {
  const [primary, secondary] = lines
  return (
    <Box
      component="button"
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      sx={{
        display: 'flex', alignItems: 'center', gap: '12px',
        width: '100%', minHeight: 64, p: '14px', textAlign: 'start',
        fontFamily: 'inherit', cursor: 'pointer',
        borderRadius: '18px',
        border: `2px solid ${selected ? tokens.accent : tokens.border}`,
        bgcolor: selected ? tokens.accentPale : tokens.surface,
        color: tokens.fg,
        transition: 'border-color 120ms, background-color 120ms',
        '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: '2px' },
      }}
    >
      <Box
        aria-hidden="true"
        sx={{
          width: 22, height: 22, flexShrink: 0, borderRadius: '99px', boxSizing: 'border-box',
          display: 'grid', placeItems: 'center',
          border: `2px solid ${selected ? tokens.accent : tokens.borderStrong}`,
        }}
      >
        <Box sx={{ width: 10, height: 10, borderRadius: '99px', bgcolor: selected ? tokens.accent : 'transparent' }} />
      </Box>
      <Box sx={{ flex: 1, minWidth: 0, display: 'grid', gap: '3px' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          <Typography component="span" sx={{ fontSize: 16, fontWeight: 800, color: tokens.fg }}>{title}</Typography>
          {badge && (
            <Box
              component="span"
              sx={{
                px: '8px', py: '1px', borderRadius: '8px', fontSize: 11, fontWeight: 700, lineHeight: 1.7,
                ...(badge.tone === 'accent'
                  ? { bgcolor: tokens.accentStrong, color: tokens.accentOn }
                  : { bgcolor: tokens.warningSoft, color: tokens.warningText }),
              }}
            >
              {badge.text}
            </Box>
          )}
        </Box>
        {primary && <Typography component="span" sx={{ fontSize: 13, color: tokens.fg }}>{primary}</Typography>}
        {secondary && <Typography component="span" sx={{ fontSize: 12, color: tokens.muted, lineHeight: 1.6 }}>{secondary}</Typography>}
      </Box>
      <Box sx={{ display: 'grid', justifyItems: 'end', gap: '1px', flexShrink: 0 }}>
        <Typography component="span" sx={{ fontSize: 16, fontWeight: 800, color: tokens.fg, whiteSpace: 'nowrap' }}>{price}</Typography>
        <Typography component="span" sx={{ fontSize: 11, color: tokens.muted, whiteSpace: 'nowrap' }}>{priceNote}</Typography>
      </Box>
    </Box>
  )
}
