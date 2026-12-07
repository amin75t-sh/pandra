import { useCallback, useState } from 'react'
import { Box } from '@mui/material'
import { PageSkeleton } from '../../shared/components/Skeletons'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { ErrorState, EmptyState } from '../../shared/components/ErrorState'
import { Paywall } from '../../shared/components/Paywall'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useToast } from '../../shared/components/Toast'
import { billingApi, billingChannel } from '../../shared/api/billingApi'
import { formatBamboo, planExpiryLabel } from '../../shared/api/billingMappers'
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

  // The header carries the standing that used to sit in a second balance card:
  // the next free top-up when there is one, else the current plan and its end.
  const mePlan = res.data?.plan
  const topUp = mePlan ? planExpiryLabel(mePlan.next_top_up_at ?? null) : null
  const ends = mePlan ? planExpiryLabel(mePlan.ends_at) : null
  const headerSubtitle = topUp
    ? `شارژ رایگان بعدی: ${topUp}`
    : mePlan?.title_fa && ends
      ? `${mePlan.title_fa} تا ${ends}`
      : undefined

  return (
    <Box className="ta-plans-page">
      <BackHeader title="خرید بامبو و اشتراک" subtitle={headerSubtitle} onBack={() => nav(-1)} />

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
