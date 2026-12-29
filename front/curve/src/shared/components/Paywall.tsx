import { useEffect, useId, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Dialog, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { DangerButton, PrimaryButton, SecondaryButton } from './Buttons'
import { useToast } from './Toast'
import { billingApi, isStoreChannel } from '../api/billingApi'
import type { BillingMe, CreditPack, DiscountValidation, FeatureState, Plan } from '../api/billingApi'
import { errorMessage } from '../api/client'
import { toEn } from '../../utils/faDigits'
import { BOTTOM_SAFE_AREA } from '../../theme/layout'
import {
  bestValuePackId,
  formatBamboo,
  planDurationLabel,
  planExpiryLabel,
  planExtraLabels,
  planFeatureLines,
  planTier,
  replacesPaidPlan,
  splitByPeriod,
  storePaymentCopy,
  tomanAmount,
} from '../api/billingMappers'
import { usePlanPurchase } from '../hooks/usePlanPurchase'
import { BambooGuide } from './BambooGuide'
import banner from '../../assets/plans/exam-banner.webp'
import bamboo from '../../assets/plans/bamboo.webp'
import bag from '../../assets/plans/bag.webp'

export interface PaywallProps {
  plans: Plan[]
  /** Bamboo packs on offer. Empty or absent: none shown. */
  packs?: CreditPack[]
  /** Current bamboo balance for the upgrade sheet. */
  balance?: number
  /** Feature key -> Persian label, from `GET /billing/me`. */
  labels: Record<string, string>
  /** The learner's current standing per feature (`GET /billing/me`): what a
   *  plan unlocks, and what its bamboo buys, are read from it. */
  current?: Record<string, FeatureState>
  channel: string
  /** The learner's current plan (`GET /billing/me`'s `plan`): buying a
   *  different one ends it early, which is confirmed first. */
  currentPlan?: BillingMe['plan'] | null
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

type Tab = 'monthly' | 'six' | 'packs'

// The checkout design uses Latin digits and comma-separated amounts.
const amount = (rials: number) => toEn(tomanAmount(rials))
const primary = { minHeight: 40, py: '8px', fontWeight: 400, fontSize: 13.5, borderRadius: '20px' }
// The same tint appears behind a selected package and an accepted code.
const selectedSurface = '#DDE7E4'

/** Shared by the full-screen checkout and the upgrade drawer. The drawer
 * supplies its own heading and safe-area padding. */
export function Paywall({
  plans, packs = [], balance, labels, current, channel, currentPlan = null, canPay, highlight, dynamicDiscount = false, header, onCredited, onBambooCredited, onLegal,
}: PaywallProps) {
  const { monthly, sixMonth } = splitByPeriod(plans)
  // Period tabs only when both lengths are on offer; else every plan shows.
  const hasPeriods = monthly.length > 0 && sixMonth.length > 0
  const groupName = useId()
  const inSheet = header != null
  const bestPackId = bestValuePackId(packs)

  const [tab, setTab] = useState<Tab>(plans.length ? 'monthly' : 'packs')
  const visiblePlans = !hasPeriods ? plans : tab === 'six' ? sixMonth : monthly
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

  const selectedPlan = tab !== 'packs' ? visiblePlans.find((p) => p.id === planId) ?? visiblePlans[0] : undefined
  const selectedPack = tab === 'packs' ? packs.find((k) => k.id === packId) ?? packs[0] : undefined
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
  const showCoupon = dynamicDiscount && channel === 'bazaar' && !!selectedId && canPay
  const couponLocked = couponBusy || busy || purchase.pending !== null

  async function applyCoupon() {
    const code = couponInput.trim()
    const id = selectedId
    if (!code || !id || couponLocked) return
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

  function selectTab(next: Tab) {
    if (next === tab) return
    purchase.reset()
    setTab(next)
    if (next === 'packs' || !hasPeriods) return

    // Keep the tier when changing duration, even after looking at packs.
    const list = next === 'six' ? sixMonth : monthly
    const previous = plans.find((p) => p.id === planId)
    const matching = previous && list.find((p) => planTier(p) === planTier(previous))
    setPlanId((matching ?? list.find((p) => p.is_featured) ?? list[0]).id)
  }

  function onContinue() {
    const code = validCoupon?.code
    if (selectedPack) void purchase.buyPack(selectedPack, code)
    else if (selectedPlan) {
      if (currentPlan && replacesPaidPlan(selectedPlan, currentPlan)) setConfirmReplace(true)
      else void purchase.buy(selectedPlan, code)
    }
  }

  const topUp = planExpiryLabel(currentPlan?.next_top_up_at ?? null)
  const ends = planExpiryLabel(currentPlan?.ends_at ?? null)
  const standing = topUp ? `شارژ رایگان بعدی: ${topUp}`
    : ends && currentPlan ? `${currentPlan.title_fa} تا ${ends}` : null

  const options: { label: string; id: Tab }[] = []
  if (hasPeriods) {
    options.push({ label: 'ماهانه', id: 'monthly' }, { label: 'شش ماهه', id: 'six' })
  } else if (plans.length) {
    options.push({ label: 'اشتراک', id: 'monthly' })
  }
  if (packs.length) options.push({ label: 'فقط بامبو', id: 'packs' })

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
      <Box sx={{
        flex: 1, minHeight: 0, overflowY: 'auto', overscrollBehavior: 'contain',
        px: inSheet ? '2px' : 'var(--checkout-gutter)', pb: '12px',
      }}>
        {header}
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', mt: '8px', mb: '16px', minHeight: 30 }}>
          <Box component="h2" sx={{ fontSize: 18, fontWeight: 700, color: tokens.accentStrong, m: 0 }}>
            پکیجت رو انتخاب کن
          </Box>
          <BambooGuide features={current} />
        </Box>

        {!inSheet && sixMonth.length > 0 && (
          <Box
            component="img"
            src={banner}
            alt="با خرید پکیج شش ماهه از امتحانات دی تا خرداد معلم خصوصی داشته باش"
            sx={{ display: 'block', width: '100%', aspectRatio: '4 / 1', borderRadius: '8px', mb: '16px' }}
          />
        )}

        {options.length > 1 && (
          <Box role="group" aria-label="نوع پکیج" sx={{
            display: 'flex', gap: '8px', bgcolor: '#EAEAEA', p: '4px', borderRadius: '24px', mb: '16px',
          }}>
            {options.map(({ label, id }) => {
              const active = id === tab
              return (
                <Box
                  key={label}
                  component="button"
                  type="button"
                  aria-pressed={active}
                  disabled={busy || couponBusy}
                  onClick={() => selectTab(id)}
                  sx={{
                    flex: 1, border: 0, borderRadius: '20px', cursor: 'pointer', minHeight: 33,
                    fontSize: 12, bgcolor: active ? '#277E7B' : 'transparent', color: active ? tokens.bg : '#626262',
                  }}
                >
                  {label}
                </Box>
              )
            })}
          </Box>
        )}

        <Box role="radiogroup" aria-label="انتخاب پکیج" sx={{ display: 'grid', gap: '12px' }}>
          {tab !== 'packs' ? visiblePlans.map((plan) => {
            const extras = planExtraLabels(plan, plans, labels, highlight)
            const description = plan.period_credits == null
              ? planFeatureLines(plan.limits, labels, highlight).map((f) => f.label).join('، ')
              : toEn(formatBamboo(plan.period_credits))
            const showDuration = !hasPeriods || (tab === 'monthly' && plan.duration_days !== 30)
            return (
              <PackageOption
                key={plan.id}
                name={groupName}
                selected={plan.id === selectedPlan?.id}
                disabled={busy || couponBusy}
                onSelect={() => { purchase.reset(); setPlanId(plan.id) }}
                title={plan.title_fa}
                description={[showDuration && planDurationLabel(plan.duration_days), description].filter(Boolean).join(' · ')}
                extra={plan.period_credits != null ? extras.join('، ') : undefined}
                image={planTier(plan) === 'pro' ? bag : bamboo}
                featured={plan.is_featured}
                price={amount(plan.price_rials)}
              />
            )
          }) : packs.map((pack) => (
            <PackageOption
              key={pack.id}
              name={groupName}
              selected={pack.id === selectedPack?.id}
              disabled={busy || couponBusy}
              onSelect={() => { purchase.reset(); setPackId(pack.id) }}
              title={pack.title_fa}
              description={`${toEn(formatBamboo(pack.credits))} · بدون انقضا`}
              image={bag}
              featured={pack.id === bestPackId}
              price={amount(pack.price_rials)}
            />
          ))}
        </Box>

        {showCoupon && (
          <Box component="form" aria-label="کد تخفیف" onSubmit={(event) => {
            event.preventDefault()
            if (validCoupon) clearCoupon()
            else void applyCoupon()
          }} sx={{ mt: '12px', display: 'grid', gap: '4px' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Box
                component="input"
                aria-label="کد تخفیف"
                placeholder="کد تخفیف دارید؟"
                autoComplete="off"
                spellCheck={false}
                value={couponInput}
                readOnly={!!validCoupon}
                disabled={couponLocked}
                onChange={(e) => {
                  setCouponInput(e.target.value)
                  setCoupon(null)
                }}
                sx={{
                  flex: 1, minWidth: 0, height: 43, px: '14px', bgcolor: tokens.surfaceRaised,
                  color: '#757575', fontSize: 13.5, border: `1px solid ${tokens.surfaceSunk}`, borderRadius: '10px',
                }}
              />
              <PrimaryButton
                type="submit"
                fullWidth={false}
                disabled={couponLocked || !couponInput.trim()}
                sx={{
                  ...primary, borderRadius: '10px', px: '12px', minWidth: validCoupon ? 65 : 67,
                  '&.Mui-disabled': { bgcolor: tokens.accent, color: tokens.accentOn, opacity: couponLocked ? 0.6 : 1 },
                }}
              >
                {couponBusy ? 'بررسی…' : validCoupon ? 'حذف' : 'اعمال'}
              </PrimaryButton>
            </Box>
            {validCoupon && (
              <Box role="status" sx={{ bgcolor: selectedSurface, color: tokens.accentStrong, borderRadius: '8px', p: '8px', fontSize: 12, lineHeight: '19px' }}>
                کد تخفیف اعمال شد و {amount(validCoupon.discount_rials)} تومان از سفارش شما کم شد!
              </Box>
            )}
            {invalidCoupon && (
              <Box role="alert" sx={{ color: tokens.error, fontSize: 12 }}>{invalidCoupon.message || 'کد تخفیف معتبر نیست.'}</Box>
            )}
          </Box>
        )}

        <Box sx={{ mt: '8px', fontSize: 11.5, lineHeight: '18px', color: tokens.muted, textAlign: 'center' }}>
          {discounted && selectedPlan && (
            <div>تخفیف فقط برای خرید اول است. تمدید با قیمت کامل انجام می‌شود.</div>
          )}
          {selectedPlan?.duration_days === 180 && selectedPlan.period_credits != null && (
            <div>بامبوی کل دوره یک‌جا شارژ می‌شود.</div>
          )}
          {inSheet && balance != null && <div>موجودی شما {formatBamboo(balance)} است.</div>}
          {standing && <div>{standing}</div>}
          <Box component="button" type="button" onClick={onLegal} sx={{
            p: '3px 8px', border: 0, bgcolor: 'transparent', cursor: 'pointer',
            textDecoration: 'underline', textUnderlineOffset: '3px',
          }}>
            شرایط استفاده و حریم خصوصی
          </Box>
        </Box>
      </Box>

      <Box sx={{
        flexShrink: 0, borderTop: `1px solid ${tokens.borderStrong}`,
        ...(inSheet ? { pt: '12px' } : {
          bgcolor: tokens.surfaceSunk, borderRadius: '8px 8px 0 0',
          px: 'var(--checkout-gutter)', pt: '16px', pb: `calc(16px + ${BOTTOM_SAFE_AREA})`,
        }),
      }}>
        {!canPay ? (
          <Box sx={{ color: tokens.warningText, fontSize: 12, textAlign: 'center' }}>
            {channel === 'web'
              ? 'خرید از سایت به‌زودی فعال می‌شود. تا آن موقع از اپ پاندرابات در کافه‌بازار اشتراک بگیر.'
              : 'پرداخت از این نسخه در دسترس نیست.'}
          </Box>
        ) : purchase.pending && purchase.pending.itemId === selectedId ? (
          <>
            <PrimaryButton sx={primary} href={purchase.pending.link}>{paymentCopy.button}</PrimaryButton>
            <Typography sx={{ mt: '6px', fontSize: 11.5, color: tokens.muted, textAlign: 'center' }}>
              {paymentCopy.hint}
            </Typography>
          </>
        ) : (
          <PrimaryButton sx={primary} disabled={busy || couponBusy || !selectedId} onClick={onContinue}>
            {busy ? (store ? 'در حال آماده‌سازی خرید…' : 'در حال انتقال به درگاه…') : `پرداخت ${amount(finalRials)} تومان`}
          </PrimaryButton>
        )}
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

function PackageOption({
  name, selected, disabled, onSelect, title, description, extra, image, featured, price,
}: {
  name: string
  selected: boolean
  disabled: boolean
  onSelect: () => void
  title: string
  description: string
  extra?: string
  image: string
  featured?: boolean
  price: string
}) {
  return (
    <Box component="label" sx={{
      position: 'relative', display: 'flex', alignItems: 'center', minHeight: 75,
      gap: '8px', py: '12px', paddingInlineStart: '12px', borderRadius: '8px',
      cursor: disabled ? 'default' : 'pointer', color: tokens.fg,
      border: `1px solid ${selected ? tokens.accent : tokens.surfaceSunk}`,
      bgcolor: selected ? selectedSurface : tokens.surfaceRaised,
      '@media (max-width: 349px)': { gap: '4px', paddingInlineStart: '8px' },
      '&:has(input:focus-visible)': { outline: `2px solid ${tokens.accentStrong}`, outlineOffset: 2 },
    }}>
      <Box component="input" type="radio" name={name} checked={selected} disabled={disabled} onChange={onSelect}
        sx={{ position: 'absolute', width: 16, height: 16, m: 0, opacity: 0, cursor: 'inherit' }}
      />
      <Box component="span" sx={{
        display: 'grid', placeItems: 'center', width: 16, height: 16, flexShrink: 0, borderRadius: '4px',
        border: `1px solid ${tokens.accent}`, bgcolor: selected ? tokens.accent : 'transparent',
      }}>
        {selected && (
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="white" strokeLinecap="round" aria-hidden="true">
            <path d="M1.5 7 5 10.5 12.5 3" />
          </svg>
        )}
      </Box>
      <Box component="img" src={image} alt="" sx={{ width: 38, height: 49, marginInlineStart: '4px', objectFit: 'contain', flexShrink: 0 }} />
      <Box component="span" sx={{ flex: 1, minWidth: 0, overflowWrap: 'anywhere', display: 'grid', gap: '4px' }}>
        <Box component="b" sx={{ fontSize: 'clamp(14px, 4.45vw, 16px)', lineHeight: '24px' }}>{title}</Box>
        <Box component="span" sx={{ display: 'flex', flexWrap: 'wrap', columnGap: '4px', fontSize: 13, lineHeight: '21px', color: tokens.muted }}>
          <span>{description}</span>
          {extra && <Box component="span" sx={{ fontSize: 11, color: tokens.accentStrong }}>+ {extra}</Box>}
        </Box>
      </Box>
      <Box component="span" sx={{
        flexShrink: 0, minWidth: 80, px: '8px', textAlign: 'center', display: 'grid',
        gap: '4px', fontSize: 13, lineHeight: '21px',
        '@media (max-width: 349px)': { px: '4px', minWidth: 72 },
        borderInlineStart: `1px solid ${selected ? 'rgba(114, 161, 148, 0.2)' : tokens.surfaceSunk}`,
      }}>
        <Box component="b" dir="ltr" sx={{ fontSize: 15, lineHeight: '24px', whiteSpace: 'nowrap' }}>{price}</Box>
        تومان
      </Box>
      {featured && (
        <Box component="span" sx={{
          position: 'absolute', top: '-9px', insetInlineEnd: '69px',
          '@media (max-width: 349px)': { insetInlineEnd: '32px', minHeight: 21 },
          display: 'flex', alignItems: 'center', gap: '4px', borderRadius: '14px', px: '8px',
          bgcolor: tokens.accent, color: tokens.accentOn, fontSize: 11, minHeight: 25,
        }}>
          <svg width="12" height="12" viewBox="0 0 13 13" fill="currentColor" aria-hidden="true">
            <path d="M7 0Q8 5 13 6Q8 7 7 13Q6 7 1 6Q6 5 7 0M2 7Q2 9 4 9Q2 9 2 12Q2 9 0 9Q2 9 2 7" />
          </svg>
          پیشنهاد ویژه
        </Box>
      )}
    </Box>
  )
}
