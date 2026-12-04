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
  bambooPerMonth,
  bambooWorthLabel,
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
            {(hasPeriods || bambooPerMonth(plans[0]) != null) && (
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                <Typography sx={{ fontSize: 12, color: tokens.muted, lineHeight: 1.7 }}>
                  {period === 'six' && hasPeriods ? 'بامبوی کل دوره یک‌جا شارژ می‌شه' : 'هر ماه بامبو شارژ می‌شه'}
                  {unlocks.length > 0 && (
                    <>
                      {' و '}
                      <Box component="b" sx={{ color: tokens.fg }}>{unlocks.join('، ')}</Box>
                      {' هم باز می‌شه'}
                    </>
                  )}
                  .
                </Typography>
                {hasPeriods && (
                  <Segmented
                    small
                    label="دورهٔ پرداخت"
                    value={period}
                    options={[['monthly', 'ماهانه'], ['six', '۶ ماهه']]}
                    onChange={switchPeriod}
                  />
                )}
              </Box>
            )}

            <Box role="radiogroup" aria-label="انتخاب اشتراک" sx={{ display: 'grid', gap: '10px' }}>
              {visiblePlans.map((plan) => (
                <PlanOption
                  key={plan.id}
                  plan={plan}
                  plans={plans}
                  monthly={monthly}
                  labels={labels}
                  current={current}
                  highlight={highlight}
                  selected={plan.id === selectedPlan?.id}
                  onSelect={() => pickPlan(plan.id)}
                />
              ))}
            </Box>
          </Box>
        )}

        {mode === 'packs' && packs.length > 0 && (
          <Box component="section" aria-label="خرید بامبو" sx={{ display: 'grid', gap: '10px' }}>
            <Typography sx={{ fontSize: 12, color: tokens.muted, lineHeight: 1.7 }}>
              یه بار می‌خری، هر وقت خواستی خرجش می‌کنی. منقضی نمی‌شه و تمدید خودکار هم نداره.
            </Typography>
            <Box role="radiogroup" aria-label="انتخاب بستهٔ بامبو" sx={{ display: 'grid', gap: '10px' }}>
              {packs.map((pack) => (
                <OptionCard
                  key={pack.id}
                  selected={pack.id === selectedPack?.id}
                  onSelect={() => pickPack(pack.id)}
                  title={pack.title_fa}
                  badge={pack.id === bestPackId ? { text: 'به‌صرفه‌تر', tone: 'warning' } : null}
                  lines={[bambooWorthLabel(pack.credits, current, { messages: true }), packUnitPriceLabel(pack)]}
                  price={tomanAmount(pack.price_rials)}
                  priceNote="تومان"
                />
              ))}
            </Box>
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
          pt: '12px', pb: '4px', mt: '4px', borderTop: `1px solid ${tokens.border}`,
          display: 'flex', flexDirection: 'column', gap: '8px',
        }}
      >
        {summaryName && (
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: '8px' }}>
            <Box sx={{ minWidth: 0 }}>
              <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{summaryName}</Typography>
              {summaryAfter && <Typography sx={{ fontSize: 12, color: tokens.muted }}>{summaryAfter}</Typography>}
            </Box>
            <Box sx={{ display: 'grid', justifyItems: 'end', gap: '2px', flexShrink: 0 }}>
              <Box sx={{ display: 'flex', alignItems: 'baseline', gap: '6px' }}>
                <Typography sx={{ fontSize: 15, fontWeight: 800, color: tokens.fg, whiteSpace: 'nowrap' }}>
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
          <Typography sx={{ color: tokens.warningText, fontSize: 12, textAlign: 'center' }}>
            {channel === 'web'
              ? 'خرید از سایت به‌زودی فعال می‌شود. فعلاً از اپ پاندرابات در کافه‌بازار خرید کن.'
              : 'پرداخت از این نسخه در دسترس نیست.'}
          </Typography>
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
            flex: small ? 'none' : 1, minHeight: small ? 32 : 44, px: small ? '10px' : '12px',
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

function PlanOption({
  plan, plans, monthly, labels, current, highlight, selected, onSelect,
}: {
  plan: Plan
  plans: Plan[]
  monthly: Plan[]
  labels: Record<string, string>
  current?: Record<string, FeatureState>
  highlight?: string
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

  const worth = bambooWorthLabel(bamboo, current)
  const extras = planExtraLabels(plan, plans, labels, highlight)
  const discount = honestDiscount(plan, monthly)
  const long = plan.duration_days > 31
  return (
    <OptionCard
      selected={selected}
      onSelect={onSelect}
      title={plan.title_fa}
      badge={badge}
      lines={[
        [`ماهی ${formatBamboo(bamboo)}`, worth].filter(Boolean).join(' · '),
        [
          extras.length ? `+ ${extras.join('، ')}` : null,
          planUnitPriceLabel(plan),
          discount ? `٪${toFa(discount.percent)} تخفیف` : null,
        ].filter(Boolean).join(' · ') || null,
      ]}
      price={tomanAmount(plan.price_rials)}
      priceNote={long ? `تومان · ${toFa(Math.round(plan.duration_days / 30))} ماه` : 'تومان در ماه'}
    />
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
