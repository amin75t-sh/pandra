import { useCallback, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { PageSkeleton } from '../../shared/components/Skeletons'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { ErrorState, EmptyState } from '../../shared/components/ErrorState'
import { Paywall } from '../../shared/components/Paywall'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useToast } from '../../shared/components/Toast'
import { billingApi, billingChannel } from '../../shared/api/billingApi'
import type { BillingMe } from '../../shared/api/billingApi'
import { formatBamboo, planExpiryLabel } from '../../shared/api/billingMappers'
import { tokens } from '../../theme/tokens'
import bambooIcon from '../../assets/bamboo.svg'
import { refreshBambooBalance } from '../../shared/hooks/useBambooBalance'

/**
 * The plans screen — entirely backend-driven. `billingApi.getPlans()` is the
 * only source of prices, titles and durations; nothing here hard-codes one
 * (a plan authored in the admin panel that this screen then contradicts
 * would not be a modular plan).
 *
 * The same `Paywall` the upgrade sheet shows, full-screen; see it and
 * `usePlanPurchase` for how buying works on the web and inside the app.
 */
export function PlansPage() {
  const nav = useNavigate()
  const toast = useToast()
  useDocumentTitle('خرید بامبو و اشتراک')
  // Fixed for the page's life, so the plan list and the checkout agree.
  const [channel] = useState(billingChannel)
  const res = useAsync(
    useCallback(async () => {
      const [plans, me] = await Promise.all([billingApi.getPlans(channel), billingApi.getMe()])
      const labels = Object.fromEntries(Object.entries(me.features).map(([key, f]) => [key, f.label_fa]))
      return { ...plans, labels, features: me.features, plan: me.plan, balance: me.credits?.balance ?? 0 }
    }, [channel]),
    { fallbackMessage: 'دریافت پلن‌ها ناموفق بود.' },
  )

  return (
    <Box className="ta-plans-page">
      <BackHeader title="خرید بامبو و اشتراک" onBack={() => nav(-1)} />

      {res.error ? (
        <ErrorState message={res.error} onRetry={() => void res.reload()} />
      ) : res.data ? (
        res.data.plans.length === 0 && (res.data.credit_packs ?? []).length === 0 ? (
          <EmptyState title="در حال حاضر پلنی برای خرید موجود نیست." />
        ) : (
          <Paywall
            plans={res.data.plans}
            packs={res.data.credit_packs ?? []}
            balance={res.data.balance}
            labels={res.data.labels}
            current={res.data.features}
            channel={channel}
            currentPlan={res.data.plan}
            canPay={res.data.gateways.length > 0}
            dynamicDiscount={res.data.dynamic_discount ?? false}
            header={<BalanceCard balance={res.data.balance} plan={res.data.plan} />}
            onCredited={(plan) => {
              toast.show(`اشتراک «${plan.title_fa}» فعال شد.`)
              // The «پلن من» card on the profile shows the new plan.
              nav('/app/profile', { replace: true })
            }}
            onBambooCredited={(balance) => {
              refreshBambooBalance()
              toast.show(`موجودی بامبوی شما ${formatBamboo(balance)} شد.`)
              void res.reload()
            }}
            onLegal={() => nav('/app/profile/legal')}
          />
        )
      ) : (
        <Box aria-busy="true"><PageSkeleton cards={5} /></Box>
      )}
    </Box>
  )
}

/** The learner's bamboo and plan: how much they have, and when it changes. */
function BalanceCard({ balance, plan }: { balance: number; plan: BillingMe['plan'] }) {
  const topUp = planExpiryLabel(plan.next_top_up_at ?? null)
  const ends = planExpiryLabel(plan.ends_at)
  const sub = [plan.title_fa, ends ? `تا ${ends}` : topUp ? `شارژ رایگان بعدی ${topUp}` : null].filter(Boolean).join(' · ')
  return (
    <Box
      component="section"
      aria-label="موجودی"
      sx={{
        mb: '16px', p: '12px 14px',
        bgcolor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: '18px',
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
        <Box sx={{ width: 44, height: 44, borderRadius: '14px', bgcolor: tokens.warningSoft, display: 'grid', placeItems: 'center', flexShrink: 0 }}>
          <Box component="img" src={bambooIcon} alt="" sx={{ width: 26, height: 26 }} />
        </Box>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography sx={{ fontSize: 16, fontWeight: 800, color: tokens.fg }}>{formatBamboo(balance)} داری</Typography>
          {sub && <Typography sx={{ fontSize: 12, color: tokens.muted }}>{sub}</Typography>}
        </Box>
      </Box>
    </Box>
  )
}
