import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { PrimaryButton } from './Buttons'
import { AppIcon } from '../icons/AppIcon'
import { isStoreChannel } from '../api/billingApi'
import type { BillingMe, CreditPack, FeatureState, Plan } from '../api/billingApi'
import bambooIcon from '../../assets/bamboo.svg'
import {
  bambooUseLines,
  bestValuePackId,
  currentCapLabel,
  formatBamboo,
  formatToman,
  packUnitPriceLabel,
  planDurationLabel,
  planFeatureLines,
  planMonthlyPriceLabel,
  planSavingLabel,
  storePaymentCopy,
} from '../api/billingMappers'
import { usePlanPurchase } from '../hooks/usePlanPurchase'

export interface PaywallProps {
  plans: Plan[]
  /** Bamboo packs on offer, under the plans. Empty or absent: none shown. */
  packs?: CreditPack[]
  /** The learner's bamboo balance, shown above the packs. */
  balance?: number
  /** Feature key -> Persian label, from `GET /billing/me`. */
  labels: Record<string, string>
  /** The learner's current standing per feature (`GET /billing/me`): each
   *  plan row is set against it, and the packs say what a bamboo buys. */
  current?: Record<string, FeatureState>
  channel: string
  /** False when this channel has no working gateway: plans are shown, not sold. */
  canPay: boolean
  /** The feature the learner just ran into; it leads the checklist. */
  highlight?: string
  /** Rendered above the checklist, inside the scrolling part. */
  header?: ReactNode
  onCredited: (plan: BillingMe['plan']) => void
  /** A bamboo pack bought in the store app landed; the new balance. */
  onBambooCredited?: (balance: number) => void
  onLegal: () => void
}

/**
 * The paywall body, modelled on RevenueCat's default template: what the plan
 * includes as a checklist, the plans as a single-choice list of cards, and one
 * call to action under them. Shared by the upgrade sheet and the plans screen
 * so the two can never offer the same plans differently.
 *
 * Everything shown comes from the backend — titles, prices, durations, caps
 * and feature labels; the badge and the monthly price are arithmetic on those.
 *
 * Laid out as a column whose top part scrolls, so inside a height-capped
 * sheet the call to action stays in reach; on a page it simply flows.
 */
export function Paywall({
  plans, packs = [], balance, labels, current, channel, canPay, highlight, header, onCredited, onBambooCredited, onLegal,
}: PaywallProps) {
  const bestPackId = bestValuePackId(packs)
  const bambooUses = current ? bambooUseLines(current) : []
  const [selectedId, setSelectedId] = useState(plans[0]?.id ?? packs[0]?.id)
  const purchase = usePlanPurchase(channel, onCredited, onBambooCredited)
  const selected = plans.find((p) => p.id === selectedId) ?? (packs.length ? undefined : plans[0])
  const selectedPack = packs.find((k) => k.id === selectedId)
  const store = isStoreChannel(channel)
  const paymentCopy = storePaymentCopy(channel)

  function select(id: string) {
    if (purchase.buyingId) return
    setSelectedId(id)
    if (purchase.pending && purchase.pending.itemId !== id) purchase.reset()
  }

  const features = selected ? planFeatureLines(selected.limits, labels, highlight) : []
  const busy = purchase.buyingId !== null

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
      <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', overscrollBehavior: 'contain', px: '2px' }}>
        {header}

        {features.length > 0 && (
          <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0, mb: '18px', display: 'grid', gap: '10px' }}>
            {features.map((f) => (
              <Box component="li" key={f.key} sx={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Box
                  sx={{
                    width: 24, height: 24, flexShrink: 0, borderRadius: '99px',
                    display: 'grid', placeItems: 'center',
                    bgcolor: tokens.accentSoft, color: tokens.accentStrong,
                    '& svg': { width: 14, height: 14 },
                  }}
                >
                  <AppIcon name="check" />
                </Box>
                <Typography sx={{ flex: 1, fontSize: 13.5, fontWeight: f.key === highlight ? 800 : 700, color: tokens.fg }}>
                  {f.label}
                </Typography>
                {/* The plan's cap, set against what the learner has now. */}
                <Box sx={{ textAlign: 'end', flexShrink: 0 }}>
                  <Typography sx={{ fontSize: 12, fontWeight: 700, color: tokens.accentStrong, whiteSpace: 'nowrap' }}>{f.detail}</Typography>
                  {current && currentCapLabel(current[f.key]) && (
                    <Typography sx={{ fontSize: 10.5, color: tokens.faint, whiteSpace: 'nowrap' }}>
                      {currentCapLabel(current[f.key])}
                    </Typography>
                  )}
                </Box>
              </Box>
            ))}
          </Box>
        )}

        {plans.length > 0 && (
          <Box role="radiogroup" aria-label="انتخاب پلن" sx={{ display: 'grid', gap: '12px', pt: '6px', pb: '4px' }}>
            {plans.map((plan) => (
              <PlanOption
                key={plan.id}
                plan={plan}
                saving={plans.length > 1 ? planSavingLabel(plan, plans) : null}
                selected={plan.id === selected?.id}
                onSelect={() => select(plan.id)}
              />
            ))}
          </Box>
        )}

        {packs.length > 0 && (
          <Box sx={{ pt: plans.length ? '18px' : '6px' }}>
            <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', mb: '10px' }}>
              <Typography component="h3" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>
                خرید بامبو
              </Typography>
              {balance != null && (
                <Typography sx={{ fontSize: 12, color: tokens.muted }}>موجودی شما: {formatBamboo(balance)}</Typography>
              )}
            </Box>
            {bambooUses.length > 0 && (
              <Typography sx={{ m: '0 0 10px', fontSize: 11.5, color: tokens.muted, lineHeight: 1.9 }}>
                بامبو هیچ‌وقت منقضی نمی‌شود. {bambooUses.map((u) => u.text).join('، ')}.
              </Typography>
            )}
            <Box role="radiogroup" aria-label="انتخاب بستهٔ بامبو" sx={{ display: 'grid', gap: '12px', pt: '6px', pb: '4px' }}>
              {packs.map((pack) => (
                <PackOption
                  key={pack.id}
                  pack={pack}
                  best={pack.id === bestPackId}
                  selected={pack.id === selectedPack?.id}
                  onSelect={() => select(pack.id)}
                />
              ))}
            </Box>
          </Box>
        )}
      </Box>

      <Box sx={{ pt: '14px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
        {!canPay ? (
          <Typography sx={{ color: tokens.warningText, fontSize: 12, textAlign: 'center' }}>
            {channel === 'web'
              ? 'خرید از سایت به‌زودی فعال می‌شود. فعلاً از اپ پاندرابات در کافه‌بازار خرید کن.'
              : 'پرداخت از این نسخه در دسترس نیست.'}
          </Typography>
        ) : purchase.pending && purchase.pending.itemId === (selectedPack?.id ?? selected?.id) ? (
          <>
            <PrimaryButton href={purchase.pending.link}>{paymentCopy.button}</PrimaryButton>
            <Typography sx={{ fontSize: 11.5, color: tokens.muted, textAlign: 'center', lineHeight: 1.8 }}>
              {paymentCopy.hint}
            </Typography>
          </>
        ) : (
          <PrimaryButton
            disabled={busy || (!selected && !selectedPack)}
            onClick={() => {
              if (selectedPack) void purchase.buyPack(selectedPack)
              else if (selected) void purchase.buy(selected)
            }}
          >
            {busy ? (store ? 'در حال آماده‌سازی خرید…' : 'در حال انتقال به درگاه…') : 'ادامه'}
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
    </Box>
  )
}

function PlanOption({
  plan, saving, selected, onSelect,
}: { plan: Plan; saving: string | null; selected: boolean; onSelect: () => void }) {
  const monthly = planMonthlyPriceLabel(plan)
  return (
    <Box
      component="button"
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      sx={{
        position: 'relative',
        display: 'flex', alignItems: 'center', gap: '12px',
        width: '100%', minHeight: 64, p: '14px 14px', textAlign: 'start',
        fontFamily: 'inherit', cursor: 'pointer',
        borderRadius: '18px',
        border: `2px solid ${selected ? tokens.accent : tokens.border}`,
        bgcolor: selected ? tokens.accentPale : tokens.surface,
        color: tokens.fg,
        transition: 'border-color 120ms, background-color 120ms',
        '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: '2px' },
      }}
    >
      {saving && (
        <Box
          component="span"
          sx={{
            position: 'absolute', top: -10, insetInlineEnd: 14,
            px: '8px', py: '2px', borderRadius: '99px',
            fontSize: 10.5, fontWeight: 800, lineHeight: 1.6,
            bgcolor: tokens.accentStrong, color: tokens.accentOn,
          }}
        >
          {saving}
        </Box>
      )}
      <Box
        aria-hidden="true"
        sx={{
          width: 22, height: 22, flexShrink: 0, borderRadius: '99px',
          display: 'grid', placeItems: 'center',
          border: `2px solid ${selected ? tokens.accent : tokens.borderStrong}`,
          bgcolor: selected ? tokens.accent : 'transparent',
          color: tokens.accentOn,
          '& svg': { width: 12, height: 12 },
        }}
      >
        {selected && <AppIcon name="check" />}
      </Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography sx={{ fontSize: 14.5, fontWeight: 800, color: tokens.fg }}>{plan.title_fa}</Typography>
        {plan.duration_days > 0 && (
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>{planDurationLabel(plan.duration_days)}</Typography>
        )}
      </Box>
      <Box sx={{ textAlign: 'end', flexShrink: 0 }}>
        <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{formatToman(plan.price_rials)}</Typography>
        {monthly && <Typography sx={{ fontSize: 11, color: tokens.muted }}>{monthly}</Typography>}
      </Box>
    </Box>
  )
}

function PackOption({
  pack, best, selected, onSelect,
}: { pack: CreditPack; best: boolean; selected: boolean; onSelect: () => void }) {
  const unit = packUnitPriceLabel(pack)
  return (
    <Box
      component="button"
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      sx={{
        position: 'relative',
        display: 'flex', alignItems: 'center', gap: '12px',
        width: '100%', minHeight: 64, p: '14px 14px', textAlign: 'start',
        fontFamily: 'inherit', cursor: 'pointer',
        borderRadius: '18px',
        border: `2px solid ${selected ? tokens.accent : tokens.border}`,
        bgcolor: selected ? tokens.accentPale : tokens.surface,
        color: tokens.fg,
        transition: 'border-color 120ms, background-color 120ms',
        '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: '2px' },
      }}
    >
      {best && (
        <Box
          component="span"
          sx={{
            position: 'absolute', top: -10, insetInlineEnd: 14,
            px: '8px', py: '2px', borderRadius: '99px',
            fontSize: 10.5, fontWeight: 800, lineHeight: 1.6,
            bgcolor: tokens.accentStrong, color: tokens.accentOn,
          }}
        >
          به‌صرفه‌ترین
        </Box>
      )}
      {/* Same single-choice marker as a plan: plans and packs are one choice. */}
      <Box
        aria-hidden="true"
        sx={{
          width: 22, height: 22, flexShrink: 0, borderRadius: '99px',
          display: 'grid', placeItems: 'center',
          border: `2px solid ${selected ? tokens.accent : tokens.borderStrong}`,
          bgcolor: selected ? tokens.accent : 'transparent',
          color: tokens.accentOn,
          '& svg': { width: 12, height: 12 },
        }}
      >
        {selected && <AppIcon name="check" />}
      </Box>
      <Box component="img" src={bambooIcon} alt="" sx={{ width: 26, height: 26, flexShrink: 0 }} />
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography sx={{ fontSize: 14.5, fontWeight: 800, color: tokens.fg }}>{pack.title_fa}</Typography>
        {unit && <Typography sx={{ fontSize: 12, color: tokens.muted }}>{unit}</Typography>}
      </Box>
      <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg, flexShrink: 0 }}>
        {formatToman(pack.price_rials)}
      </Typography>
    </Box>
  )
}
