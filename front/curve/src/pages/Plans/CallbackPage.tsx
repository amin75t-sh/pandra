import { Box, Typography } from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { PrimaryButton } from '../../shared/components/Buttons'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { paymentCallbackCopy } from '../../shared/api/billingMappers'
import { tokens } from '../../theme/tokens'

const TONE_COLOR = {
  success: tokens.success,
  failure: tokens.error,
  pending: tokens.warningText,
} as const

/**
 * Landing page after the gateway's own callback (`GET
 * /api/app/billing/callback/{gateway}`) 303s the learner back here with
 * `?status=...`. `paymentCallbackCopy` covers all three values
 * `BillingService.handle_callback` can leave on `payment.status` — `paid`,
 * `failed`, and the not-a-decline `pending` (a verification transport
 * failure; the charge may already have gone through) — see its doc comment
 * for why `pending` must not read as `failed`.
 */
export function CallbackPage() {
  const nav = useNavigate()
  const [params] = useSearchParams()
  useDocumentTitle('نتیجهٔ پرداخت')
  const credits = Number(params.get('credits')) || null
  const copy = paymentCallbackCopy(params.get('status'), credits)

  const goHome = () => nav('/app/home', { replace: true })

  return (
    <Box className="ta-plans-callback-page">
      <BackHeader title="نتیجهٔ پرداخت" onBack={goHome} />
      <Card p="20px" sx={{ display: 'flex', flexDirection: 'column', gap: '12px', textAlign: 'center' }}>
        <Typography sx={{ fontSize: 15, fontWeight: 800, color: TONE_COLOR[copy.tone] }}>
          {copy.title}
        </Typography>
        <Typography sx={{ fontSize: 12.5, color: tokens.muted, lineHeight: 1.9 }}>
          {copy.body}
        </Typography>
        <PrimaryButton onClick={goHome}>بازگشت به خانه</PrimaryButton>
      </Card>
    </Box>
  )
}
