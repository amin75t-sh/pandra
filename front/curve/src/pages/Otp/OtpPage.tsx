import { useEffect, useState } from 'react'
import { Box, Typography, CircularProgress, Alert } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { OtpInput } from './components/OtpInput'
import { ResendTimer } from './components/ResendTimer'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { ScreenHeader } from '../../shared/components/ScreenHeader'
import { useAuth } from '../../shared/hooks/useAuth'
import { requestOtp, verifyOtp } from '../../shared/api/authApi'
import { ApiError } from '../../shared/api/client'
import { toFa } from '../../utils/faDigits'

const CODE_LEN = 5

/** OTP screen (کد تأیید) — verifies the code and starts the session. */
export function OtpPage() {
  const nav = useNavigate()
  const loc = useLocation()
  const { phone, saveSession } = useAuth()
  const [code, setCode] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [devCode, setDevCode] = useState<string | null>(
    (loc.state as { devCode?: string | null } | null)?.devCode ?? null,
  )

  // no phone in context (e.g. direct nav / refresh) → go back to phone entry
  useEffect(() => {
    if (!phone) nav('/phone', { replace: true })
  }, [phone, nav])

  async function submit(value = code) {
    if (value.length < CODE_LEN || loading) return
    setError('')
    setLoading(true)
    try {
      const res = await verifyOtp(phone, value)
      saveSession(res)
      nav('/welcome', { replace: true })
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'خطایی رخ داد.')
      setCode('')
    } finally {
      setLoading(false)
    }
  }

  async function resend() {
    try {
      const res = await requestOtp(phone)
      setDevCode(res.dev_code ?? null)
      setError('')
      if (res.dev_code) console.info('DEV OTP code:', res.dev_code)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'خطایی رخ داد.')
    }
  }

  return (
    <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column' }}>
      <ScreenHeader onBack={() => nav('/phone')} />
      <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'space-between', p: 3, pt: 1 }}>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
          <Typography variant="h1" sx={{ fontSize: 24 }}>
            کد تأیید رو وارد کن
          </Typography>
          <Typography sx={{ color: 'text.secondary' }}>
            کد به شماره{' '}
            <Box component="b" sx={{ color: 'text.primary' }}>
              {toFa(phone.replace('+98', '0'))}
            </Box>{' '}
            ارسال شد.
          </Typography>
          <Box sx={{ height: 24 }} />

          <OtpInput value={code} onChange={setCode} onComplete={(v) => submit(v)} />

          {devCode && (
            <Alert severity="info" sx={{ mt: 2, fontSize: 13 }}>
              کد آزمایشی (حالت توسعه): <b>{toFa(devCode)}</b>
            </Alert>
          )}
          {error && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {error}
            </Alert>
          )}

          <ResendTimer onResend={resend} />
        </Box>

        <PrimaryButton onClick={() => submit()} disabled={loading || code.length < CODE_LEN}>
          {loading ? <CircularProgress size={24} color="inherit" /> : 'تأیید و ادامه'}
        </PrimaryButton>
      </Box>
    </Box>
  )
}
