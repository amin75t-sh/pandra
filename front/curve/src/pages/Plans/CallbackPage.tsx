import { Box, Typography } from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { PrimaryButton } from '../../shared/components/Buttons'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { tokens } from '../../theme/tokens'

/**
 * Landing page after the gateway's own callback (`GET
 * /api/app/billing/callback/{gateway}`) 303s the learner back here with
 * `?status=paid|failed` — the two terminal values `BillingService` ever
 * writes to `payment.status` before that redirect.
 */
export function CallbackPage() {
  const nav = useNavigate()
  const [params] = useSearchParams()
  useDocumentTitle('نتیجهٔ پرداخت')
  const ok = params.get('status') === 'paid'

  const goHome = () => nav('/app/home', { replace: true })

  return (
    <Box className="ta-plans-callback-page">
      <BackHeader title="نتیجهٔ پرداخت" onBack={goHome} />
      <Card p="20px" sx={{ display: 'flex', flexDirection: 'column', gap: '12px', textAlign: 'center' }}>
        <Typography sx={{ fontSize: 15, fontWeight: 800, color: ok ? tokens.success : tokens.error }}>
          {ok ? 'پرداخت با موفقیت انجام شد' : 'پرداخت ناموفق بود'}
        </Typography>
        <Typography sx={{ fontSize: 12.5, color: tokens.muted, lineHeight: 1.9 }}>
          {ok
            ? 'پلن شما فعال شد. می‌توانید از امکانات جدید استفاده کنید.'
            : 'پرداخت انجام نشد یا لغو شد. می‌توانید دوباره از صفحهٔ پلن‌ها تلاش کنید.'}
        </Typography>
        <PrimaryButton onClick={goHome}>بازگشت به خانه</PrimaryButton>
      </Card>
    </Box>
  )
}
