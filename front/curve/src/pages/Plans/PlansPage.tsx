import { useCallback, useState } from 'react'
import { Box } from '@mui/material'
import { PageSkeleton } from '../../shared/components/Skeletons'
import { useNavigate } from 'react-router-dom'
import { APP_INLINE_GUTTER } from '../../theme/layout'
import { space, tokens } from '../../theme/tokens'
import { AppIcon } from '../../shared/icons/AppIcon'
import coin from '../../assets/plans/coin.webp'
import { ErrorState, EmptyState } from '../../shared/components/ErrorState'
import { Paywall } from '../../shared/components/Paywall'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useToast } from '../../shared/components/Toast'
import { billingApi, billingChannel } from '../../shared/api/billingApi'
import { formatBamboo } from '../../shared/api/billingMappers'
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
  useDocumentTitle('خرید پکیج')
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

  const balance = res.data?.balance
  return (
    <Box className="ta-plans-page" sx={{
      display: 'flex', flexDirection: 'column', height: '100dvh',
      mt: '-20px', mx: `calc(-1 * ${APP_INLINE_GUTTER})`, bgcolor: tokens.bg,
      '--checkout-gutter': space[4],
      // The taller frame leaves a 12px inset above the balance chip.
      pt: 'env(safe-area-inset-top, 0px)',
      '@media (min-height: 730px)': { pt: 'max(12px, env(safe-area-inset-top, 0px))' },
    }}>
      <Box component="header" sx={{
        display: 'grid', gridTemplateColumns: '1fr auto 1fr', alignItems: 'center',
        px: 'var(--checkout-gutter)', minHeight: 40, flexShrink: 0, color: tokens.accent,
      }}>
        <Box component="button" type="button" onClick={() => nav(-1)} sx={{
          justifySelf: 'start', display: 'flex', alignItems: 'center', gap: 0,
          height: 40, p: 0, border: 0, bgcolor: 'transparent', fontSize: 14, cursor: 'pointer',
        }}>
          <AppIcon name="back" sx={{ width: 24 }} /> بازگشت
        </Box>
        <Box component="h1" sx={{ m: 0, fontSize: 15, fontWeight: 400, color: tokens.muted }}>خرید پکیج</Box>
        {balance != null && (
          <Box aria-label={`موجودی بامبو: ${balance}`} sx={{
            justifySelf: 'end', display: 'flex', alignItems: 'center', gap: '4px', px: '7px',
            border: '1px solid currentColor', borderRadius: '8px', minHeight: 40, minWidth: 85, justifyContent: 'center', fontWeight: 500, fontSize: 13,
          }}>
            {balance}
            <img src={coin} alt="" width="20" height="20" />
          </Box>
        )}
      </Box>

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
        <Box aria-busy="true" sx={{ px: 'var(--checkout-gutter)', overflowY: 'auto' }}><PageSkeleton cards={5} /></Box>
      )}
    </Box>
  )
}
