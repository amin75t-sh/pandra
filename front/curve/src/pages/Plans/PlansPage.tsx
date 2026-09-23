import { useCallback, useState } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { ErrorState, EmptyState } from '../../shared/components/ErrorState'
import { PrimaryButton } from '../../shared/components/Buttons'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useToast } from '../../shared/components/Toast'
import { billingApi } from '../../shared/api/billingApi'
import type { Plan } from '../../shared/api/billingApi'
import { errorMessage } from '../../shared/api/client'
import { formatRials, planDurationLabel } from '../../shared/api/billingMappers'
import { tokens } from '../../theme/tokens'

/**
 * The plans screen — entirely backend-driven. `billingApi.getPlans()` is the
 * only source of prices, titles and durations; nothing here hard-codes one
 * (a plan authored in the admin panel that this screen then contradicts
 * would not be a modular plan).
 */
export function PlansPage() {
  const nav = useNavigate()
  const toast = useToast()
  useDocumentTitle('پلن‌ها')
  const [buyingId, setBuyingId] = useState<string | null>(null)
  const res = useAsync(useCallback(() => billingApi.getPlans(), []), {
    fallbackMessage: 'دریافت پلن‌ها ناموفق بود.',
  })

  async function buy(plan: Plan) {
    if (buyingId) return
    setBuyingId(plan.id)
    try {
      const { redirect_url } = await billingApi.checkout(plan.id)
      window.location.href = redirect_url
    } catch (e) {
      toast.show(errorMessage(e, 'شروع خرید ناموفق بود.'))
      setBuyingId(null)
    }
  }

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
                {canPay && (
                  <PrimaryButton disabled={buyingId === plan.id} onClick={() => void buy(plan)}>
                    {buyingId === plan.id ? 'در حال انتقال به درگاه…' : 'خرید این پلن'}
                  </PrimaryButton>
                )}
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
