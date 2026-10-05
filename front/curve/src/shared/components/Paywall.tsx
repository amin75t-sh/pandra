import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { PrimaryButton } from './Buttons'
import { AppIcon } from '../icons/AppIcon'
import { isStoreChannel } from '../api/billingApi'
import type { BillingMe, Plan } from '../api/billingApi'
import {
  formatRials,
  planDurationLabel,
  planFeatureLines,
  planMonthlyPriceLabel,
  planSavingLabel,
  storePaymentCopy,
} from '../api/billingMappers'
import { usePlanPurchase } from '../hooks/usePlanPurchase'

export interface PaywallProps {
  plans: Plan[]
  /** Feature key -> Persian label, from `GET /billing/me`. */
  labels: Record<string, string>
  channel: string
  /** False when this channel has no working gateway: plans are shown, not sold. */
  canPay: boolean
  /** The feature the learner just ran into; it leads the checklist. */
  highlight?: string
  /** Rendered above the checklist, inside the scrolling part. */
  header?: ReactNode
  onCredited: (plan: BillingMe['plan']) => void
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
  plans, labels, channel, canPay, highlight, header, onCredited, onLegal,
}: PaywallProps) {
  const [selectedId, setSelectedId] = useState(plans[0]?.id)
  const purchase = usePlanPurchase(channel, onCredited)
  const selected = plans.find((p) => p.id === selectedId) ?? plans[0]
  const store = isStoreChannel(channel)
  const paymentCopy = storePaymentCopy(channel)

  function select(plan: Plan) {
    if (purchase.buyingId) return
    setSelectedId(plan.id)
    if (purchase.pending && purchase.pending.planId !== plan.id) purchase.reset()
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
                <Typography sx={{ fontSize: 12, color: tokens.muted, whiteSpace: 'nowrap' }}>{f.detail}</Typography>
              </Box>
            ))}
          </Box>
        )}

        <Box role="radiogroup" aria-label="انتخاب پلن" sx={{ display: 'grid', gap: '12px', pt: '6px', pb: '4px' }}>
          {plans.map((plan) => (
            <PlanOption
              key={plan.id}
              plan={plan}
              saving={plans.length > 1 ? planSavingLabel(plan, plans) : null}
              selected={plan.id === selected?.id}
              onSelect={() => select(plan)}
            />
          ))}
        </Box>
      </Box>

      <Box sx={{ pt: '14px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
        {!canPay ? (
          <Typography sx={{ color: tokens.warningText, fontSize: 12, textAlign: 'center' }}>
            پرداخت از این نسخه در دسترس نیست.
          </Typography>
        ) : purchase.pending && purchase.pending.planId === selected?.id ? (
          <>
            <PrimaryButton href={purchase.pending.link}>{paymentCopy.button}</PrimaryButton>
            <Typography sx={{ fontSize: 11.5, color: tokens.muted, textAlign: 'center', lineHeight: 1.8 }}>
              {paymentCopy.hint}
            </Typography>
          </>
        ) : (
          <PrimaryButton disabled={busy || !selected} onClick={() => selected && void purchase.buy(selected)}>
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
        <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{formatRials(plan.price_rials)}</Typography>
        {monthly && <Typography sx={{ fontSize: 11, color: tokens.muted }}>{monthly}</Typography>}
      </Box>
    </Box>
  )
}
