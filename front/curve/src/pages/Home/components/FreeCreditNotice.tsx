import { useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'
import { useAuth } from '../../../shared/hooks/useAuth'
import { useBillingMe } from '../../../shared/hooks/useBambooBalance'
import { trackEvent } from '../../../shared/api/analyticsApi'

const safeGet = (key: string): string | null => {
  try { return localStorage.getItem(key) } catch { return null }
}
const safeSet = (key: string, value: string): void => {
  try { localStorage.setItem(key, value) } catch { /* non-fatal */ }
}

/**
 * B2 · first-login gift intro + month grant notice.
 *
 * Both messages are driven only by real ledger facts in `/billing/me`
 * (`free_credit.welcome.granted` / `free_credit.monthly.granted`), never by
 * a page visit or notification open — those are idempotent and cannot create
 * a charge. The welcome card shows once per account; the monthly line shows
 * once per recorded month reference.
 */
export function FreeCreditNotice() {
  const { user } = useAuth()
  const me = useBillingMe()
  const [showWelcome, setShowWelcome] = useState(false)
  const [monthlyAmount, setMonthlyAmount] = useState<number | null>(null)

  const displayed = useRef('')
  const credit = me?.free_credit
  const uid = user?.id ?? ''
  const balance = me?.credits?.balance ?? null
  const price = me?.features?.['tutor.message']?.credit_price ?? null

  useEffect(() => {
    if (!uid || !credit?.policy_enabled) {
      setShowWelcome(false)
      setMonthlyAmount(null)
      return
    }
    const welcomeKey = `ta.welcomeGiftSeen.${uid}`
    if (displayed.current === uid) return
    displayed.current = uid
    if (credit.welcome.granted && credit.welcome.amount > 0
        && !credit.welcome.seen && !safeGet(welcomeKey)) {
      setShowWelcome(true)
      safeSet(welcomeKey, '1')
      trackEvent('welcome_gift_seen')
    } else {
      setShowWelcome(false)
    }
    if (credit.monthly.granted && credit.monthly.amount > 0) {
      const ref = credit.monthly.ref ?? credit.monthly.month
      const monthKey = `ta.monthlyTopUpSeen.${uid}.${ref}`
      if (!safeGet(monthKey)) {
        setMonthlyAmount(credit.monthly.amount)
        safeSet(monthKey, '1')
      } else {
        setMonthlyAmount(null)
      }
    } else {
      setMonthlyAmount(null)
    }
  }, [uid, credit])

  if (monthlyAmount != null && !showWelcome) {
    return (
      <Box
        className="ta-free-credit-monthly"
        role="status"
        sx={{
          mb: '14px', px: '12px', py: '9px', borderRadius: '12px',
          border: `1px solid ${tokens.border}`, bgcolor: tokens.surface,
          color: tokens.accent, fontSize: 12, fontWeight: 700, textAlign: 'center',
        }}
      >
        {toFa(monthlyAmount)} بامبو به موجودیت اضافه شد
      </Box>
    )
  }

  if (!showWelcome || !credit) return null
  const welcomeAmount = credit.welcome.amount
  const monthly = credit.monthly_credits

  return (
    <Box
      className="ta-welcome-gift"
      sx={{
        mb: '16px', p: '14px', borderRadius: '16px',
        border: `1px solid ${tokens.amberBorder}`, bgcolor: tokens.amberSoft,
        color: tokens.amberText,
      }}
    >
      <Typography sx={{ m: 0, fontSize: 13, fontWeight: 800, lineHeight: 1.9 }}>
        {toFa(welcomeAmount)} بامبو گرفتی. از ماه بعد، هر ماه {toFa(monthly)} بامبو به موجودیت اضافه می‌شه.
      </Typography>
      {balance != null && (
        <Typography sx={{ m: '6px 0 10px', fontSize: 11.5, lineHeight: 1.8 }}>
          موجودی فعلی: {toFa(balance)} بامبو
          {price != null ? ` · هزینهٔ پیام متنی: ${toFa(price)} بامبو` : ''}
        </Typography>
      )}
      <Box
        component="button"
        type="button"
        onClick={() => document.getElementById('home-question')?.focus()}
        sx={{
          px: '14px', py: '9px', border: 0, borderRadius: '11px',
          bgcolor: tokens.tealDark, color: tokens.accentOn,
          fontFamily: 'inherit', fontSize: 12.5, fontWeight: 800, cursor: 'pointer',
        }}
      >
        اولین سؤالم رو بپرسم
      </Box>
    </Box>
  )
}
