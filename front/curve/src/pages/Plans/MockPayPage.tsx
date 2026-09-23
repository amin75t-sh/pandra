import { Box, Typography } from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { formatRials } from '../../shared/api/billingMappers'
import { tokens } from '../../theme/tokens'

/**
 * The mock gateway's own page — `MockGateway.start` (backend) builds its
 * `redirect_url` as `/app/plans/mock-pay?ref=...&callback=...&amount=...`,
 * which lands here. `callback` is a *backend* URL
 * (`/api/app/billing/callback/mock`), not a frontend route, so both buttons
 * do a real browser navigation rather than `useNavigate()` — the backend
 * verifies the result and 303s back to `/app/plans/callback`.
 */
export function MockPayPage() {
  const nav = useNavigate()
  const [params] = useSearchParams()
  useDocumentTitle('پرداخت آزمایشی')

  const ref = params.get('ref') ?? ''
  const callback = params.get('callback') ?? ''
  const amountParam = params.get('amount')
  const amount = amountParam !== null ? Number(amountParam) : null

  function finish(result: 'ok' | 'cancel') {
    if (!callback) return
    window.location.href = `${callback}?result=${result}&ref=${encodeURIComponent(ref)}`
  }

  return (
    <Box className="ta-mock-pay-page">
      <BackHeader title="پرداخت آزمایشی" onBack={() => nav('/app/plans')} />
      <Card p="20px" sx={{ display: 'flex', flexDirection: 'column', gap: '14px', textAlign: 'center' }}>
        <Typography sx={{ fontSize: 12.5, color: tokens.muted }}>
          این یک درگاه آزمایشی است — هیچ پرداخت واقعی انجام نمی‌شود.
        </Typography>
        {amount !== null && !Number.isNaN(amount) && (
          <Typography sx={{ fontSize: 18, fontWeight: 800, color: tokens.fg }}>
            {formatRials(amount)}
          </Typography>
        )}
        <PrimaryButton onClick={() => finish('ok')}>پرداخت موفق</PrimaryButton>
        <SecondaryButton onClick={() => finish('cancel')}>انصراف</SecondaryButton>
      </Card>
    </Box>
  )
}
