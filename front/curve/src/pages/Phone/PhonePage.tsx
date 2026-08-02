import { useState } from 'react'
import { Box, Typography, CircularProgress } from '@mui/material'
import LockOutlinedIcon from '@mui/icons-material/LockOutlined'
import { useLocation, useNavigate } from 'react-router-dom'
import { PhoneField } from './components/PhoneField'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { ScreenHeader } from '../../shared/components/ScreenHeader'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { requestOtp } from '../../shared/api/authApi'
import { errorMessage } from '../../shared/api/client'
import { normalizePhone, isValidPhone } from '../../utils/phone'

/** Phone screen (شماره موبایل) — requests an OTP for the entered number. */
export function PhonePage() {
  const nav = useNavigate()
  const loc = useLocation()
  const { setPhone } = useAuth()
  const [value, setValue] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  // Set by AuthGuard when it intercepted a protected route; carried through the
  // OTP screen so verification returns the user where they were heading.
  const from = (loc.state as { from?: string } | null)?.from

  useDocumentTitle('ورود')

  async function submit() {
    const canonical = normalizePhone(value)
    if (!canonical) {
      setError('شماره موبایل نامعتبر است.')
      return
    }
    setError('')
    setLoading(true)
    try {
      const res = await requestOtp(canonical)
      setPhone(canonical)
      if (res.dev_code) console.info('DEV OTP code:', res.dev_code)
      nav('/otp', { state: { devCode: res.dev_code ?? null, from } })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column' }}>
      <ScreenHeader onBack={() => nav('/')} />
      <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'space-between', p: 3, pt: 1 }}>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
          <Typography variant="h1" sx={{ fontSize: 24 }}>
            شماره موبایلت رو وارد کن
          </Typography>
          <Typography sx={{ color: 'text.secondary' }}>یک کد تأیید ۵ رقمی برات می‌فرستیم.</Typography>
          <Box sx={{ height: 18 }} />
          <PhoneField
            value={value}
            onChange={(v) => {
              setValue(v)
              if (error) setError('')
            }}
            error={Boolean(error)}
            helperText={error || 'شماره‌ات فقط برای ورود استفاده می‌شود.'}
            onEnter={submit}
          />
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 1.5 }}>
            <LockOutlinedIcon sx={{ fontSize: 18, color: 'action.active' }} />
            <Typography variant="caption" sx={{ color: 'text.secondary' }}>
              اطلاعات تو نزد ما امن می‌ماند.
            </Typography>
          </Box>
        </Box>

        <PrimaryButton onClick={submit} disabled={loading || !isValidPhone(value)}>
          {loading ? <CircularProgress size={24} color="inherit" /> : 'ارسال کد تأیید'}
        </PrimaryButton>
      </Box>
    </Box>
  )
}
