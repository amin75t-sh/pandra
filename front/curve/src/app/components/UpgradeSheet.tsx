import { useEffect, useState } from 'react'
import { Box, Drawer, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { PrimaryButton } from '../../shared/components/Buttons'
import { PAYMENT_REQUIRED_EVENT } from '../../shared/api/client'
import type { PaymentRequiredDetail } from '../../shared/api/client'
import { upgradeSheetCopy, resetsAtLabel } from '../../shared/api/billingMappers'
import { router } from '../router'

/**
 * Global upgrade sheet — the one place a spent quota or an out-of-plan
 * feature is handled, instead of every screen re-inventing it. Opens on
 * `PAYMENT_REQUIRED_EVENT`, which fires on every 402 from both `apiFetch` and
 * the tutor's streaming path (see `client.ts`).
 *
 * Mounted once in `AppProviders`, alongside the 401 listener — which sits
 * *outside* `<RouterProvider>` (see `App.tsx`), so `useNavigate()` isn't
 * available here. Navigation goes through the router instance's own
 * `.navigate()` instead, the same imperative escape hatch React Router
 * documents for code outside the component tree.
 */
export function UpgradeSheet() {
  const [detail, setDetail] = useState<PaymentRequiredDetail | null>(null)

  useEffect(() => {
    const onPaymentRequired = (e: Event) => {
      setDetail((e as CustomEvent<PaymentRequiredDetail>).detail)
    }
    window.addEventListener(PAYMENT_REQUIRED_EVENT, onPaymentRequired)
    return () => window.removeEventListener(PAYMENT_REQUIRED_EVENT, onPaymentRequired)
  }, [])

  const open = detail != null
  const close = () => setDetail(null)

  // Narrow on `code` before trusting `resets_at` — it's only populated for
  // QUOTA_EXCEEDED (PLAN_REQUIRED only ever carries {feature}).
  const copy = detail && upgradeSheetCopy(detail)
  const resets = detail?.code === 'QUOTA_EXCEEDED' ? resetsAtLabel(detail.resets_at) : null

  return (
    <Drawer
      anchor="bottom"
      open={open}
      onClose={close}
      slotProps={{
        paper: {
          sx: {
            maxWidth: 430, mx: 'auto',
            borderTopLeftRadius: '22px', borderTopRightRadius: '22px',
            p: '18px', bgcolor: tokens.bg,
          },
        },
      }}
    >
      <Box aria-hidden="true" sx={{ width: 40, height: 4, borderRadius: '99px', bgcolor: tokens.border, mx: 'auto', mb: '14px' }} />
      {copy && (
        <>
          <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, textAlign: 'center', color: tokens.fg }}>
            {copy.title}
          </Typography>
          {copy.body && (
            <Typography sx={{ mt: '8px', color: tokens.muted, fontSize: 12.5, textAlign: 'center', lineHeight: 1.9 }}>
              {copy.body}
            </Typography>
          )}
          {resets && (
            <Typography sx={{ mt: '6px', color: tokens.faint, fontSize: 11, textAlign: 'center' }}>
              بازنشانی: {resets}
            </Typography>
          )}
          <Box sx={{ mt: '18px' }}>
            <PrimaryButton
              onClick={() => {
                close()
                void router.navigate('/app/plans')
              }}
            >
              مشاهدهٔ پلن‌ها
            </PrimaryButton>
          </Box>
        </>
      )}
    </Drawer>
  )
}
