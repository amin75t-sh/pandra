import { useState } from 'react'
import { Typography, CircularProgress } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { PhoneField } from './components/PhoneField'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { AuthMascotCard } from '../../shared/components/AuthMascotCard'
import { tokens } from '../../theme/tokens'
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
    <AuthMascotCard
      onBack={() => nav('/')}
      footer={
        <PrimaryButton
          onClick={submit}
          disabled={loading || !isValidPhone(value)}
          sx={{ borderRadius: `${tokens.radiusLg}px` }}
        >
          {loading ? <CircularProgress size={24} color="inherit" /> : 'ادامه'}
        </PrimaryButton>
      }
    >
      <Typography variant="h1" sx={{ fontSize: 14, textAlign: 'start', fontWeight: 400, color: tokens.accentStrong, my: 1 }}>
        برای ورود و ثبت‌نام لطفا شماره موبایل خود را وارد کنید
      </Typography>
      <PhoneField
        value={value}
        onChange={(v) => {
          setValue(v.slice(0, 11))
          if (error) setError('')
        }}
        error={Boolean(error)}
        onEnter={submit}
      />
    </AuthMascotCard>
  )
}
