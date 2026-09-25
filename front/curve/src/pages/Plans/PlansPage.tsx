import { useCallback, useEffect, useState } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { ErrorState, EmptyState } from '../../shared/components/ErrorState'
import { PrimaryButton } from '../../shared/components/Buttons'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useToast } from '../../shared/components/Toast'
import { billingApi, billingChannel, isStoreChannel } from '../../shared/api/billingApi'
import type { BillingMe, Plan } from '../../shared/api/billingApi'
import { errorMessage } from '../../shared/api/client'
import { formatRials, planDurationLabel } from '../../shared/api/billingMappers'
import { tokens } from '../../theme/tokens'

/** A store purchase handed to the app, waiting for the learner to come back. */
interface StorePurchase {
  planId: string
  planKey: string
  /** `pandra://purchase?sku=…&order=…`, from checkout. */
  link: string
  /** The caller's plan when the purchase started, to tell a new credit from
   *  a subscription that was already there. */
  before: BillingMe['plan']
}

/** How long after returning to give the app's verify call a second chance. */
const RECHECK_MS = 2000

function credited(purchase: StorePurchase, now: BillingMe['plan']): boolean {
  if (now.key !== purchase.planKey) return false
  return purchase.before.key !== purchase.planKey || now.ends_at !== purchase.before.ends_at
}

/**
 * The plans screen — entirely backend-driven. `billingApi.getPlans()` is the
 * only source of prices, titles and durations; nothing here hard-codes one
 * (a plan authored in the admin panel that this screen then contradicts
 * would not be a modular plan).
 *
 * Inside the Android app the purchase is Cafe Bazaar's, made by the app's
 * native purchase screen, so buying takes two taps: the first asks the server
 * for an order and turns the button into a link to that screen, the second
 * follows it. The link must be a real anchor the learner taps — Chrome only
 * hands a custom scheme to the app on a user gesture, and the gesture from
 * the first tap has lapsed by the time checkout answers. The app verifies the
 * purchase with the server before it closes, so coming back here is the cue
 * to look at the plan again.
 */
export function PlansPage() {
  const nav = useNavigate()
  const toast = useToast()
  useDocumentTitle('پلن‌ها')
  // Fixed for the page's life, so the plan list and the checkout agree.
  const [channel] = useState(billingChannel)
  const store = isStoreChannel(channel)
  const [buyingId, setBuyingId] = useState<string | null>(null)
  const [purchase, setPurchase] = useState<StorePurchase | null>(null)
  const res = useAsync(useCallback(() => billingApi.getPlans(channel), [channel]), {
    fallbackMessage: 'دریافت پلن‌ها ناموفق بود.',
  })

  async function buy(plan: Plan) {
    if (buyingId) return
    setBuyingId(plan.id)
    try {
      if (store) {
        const [{ redirect_url }, me] = await Promise.all([
          billingApi.checkout(plan.id, channel),
          billingApi.getMe(),
        ])
        setPurchase({ planId: plan.id, planKey: plan.key, link: redirect_url, before: me.plan })
        setBuyingId(null)
      } else {
        const { redirect_url } = await billingApi.checkout(plan.id, channel)
        window.location.href = redirect_url
      }
    } catch (e) {
      toast.show(errorMessage(e, 'شروع خرید ناموفق بود.'))
      setBuyingId(null)
    }
  }

  // Back from the app's purchase screen: credited, or quietly start over. A
  // cancel in Bazaar and a verify the app is still retrying look the same
  // from here, and neither is a failed payment, so neither says so.
  useEffect(() => {
    if (!purchase) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    async function check(retry: boolean) {
      try {
        const me = await billingApi.getMe()
        if (cancelled) return
        if (credited(purchase!, me.plan)) {
          toast.show(`اشتراک «${me.plan.title_fa}» فعال شد.`)
          nav('/app/profile/settings', { replace: true })
          return
        }
      } catch {
        if (cancelled) return
      }
      if (retry) timer = setTimeout(() => void check(false), RECHECK_MS)
      else setPurchase(null)
    }

    function onVisible() {
      if (document.visibilityState !== 'visible') return
      clearTimeout(timer)
      void check(true)
    }

    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [purchase, nav, toast])

  const canPay = (res.data?.gateways.length ?? 0) > 0

  return (
    <Box className="ta-plans-page">
      <BackHeader title="پلن‌ها" onBack={() => nav('/app/profile/settings')} />

      {res.error ? (
        <ErrorState message={res.error} onRetry={() => void res.reload()} />
      ) : res.data ? (
        res.data.plans.length === 0 ? (
          <EmptyState title="در حال حاضر پلنی برای خرید موجود نیست." />
        ) : (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {!canPay && (
              <Typography sx={{ color: tokens.warningText, fontSize: 12, textAlign: 'center', mb: '4px' }}>
                پرداخت از این نسخه در دسترس نیست.
              </Typography>
            )}
            {res.data.plans.map((plan) => (
              <Card key={plan.id} p="16px" sx={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                <Typography sx={{ fontSize: 15, fontWeight: 800, color: tokens.fg }}>{plan.title_fa}</Typography>
                <Typography sx={{ fontSize: 13, color: tokens.muted }}>
                  {formatRials(plan.price_rials)}
                  {plan.duration_days > 0 ? ` · ${planDurationLabel(plan.duration_days)}` : ''}
                </Typography>
                {canPay &&
                  (purchase?.planId === plan.id ? (
                    <>
                      <PrimaryButton href={purchase.link}>پرداخت با کافه‌بازار</PrimaryButton>
                      <Typography sx={{ fontSize: 12, color: tokens.muted, textAlign: 'center' }}>
                        صفحهٔ پرداخت بازار باز می‌شود؛ بعد از خرید به همین‌جا برمی‌گردید.
                      </Typography>
                    </>
                  ) : (
                    <PrimaryButton disabled={buyingId === plan.id} onClick={() => void buy(plan)}>
                      {buyingId === plan.id
                        ? store ? 'در حال آماده‌سازی خرید…' : 'در حال انتقال به درگاه…'
                        : 'خرید این پلن'}
                    </PrimaryButton>
                  ))}
              </Card>
            ))}
          </Box>
        )
      ) : (
        <Box sx={{ display: 'grid', placeItems: 'center', p: 4 }}><CircularProgress size={24} /></Box>
      )}
    </Box>
  )
}
