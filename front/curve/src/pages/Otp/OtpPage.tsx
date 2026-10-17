import { useEffect, useState } from 'react'
import { Box, Typography, CircularProgress, Alert } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { OtpInput } from './components/OtpInput'
import { ResendTimer } from './components/ResendTimer'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { AuthMascotCard } from '../../shared/components/AuthMascotCard'
import otpMascot from '../../assets/img/authImg/otp.webp'
import { tokens } from '../../theme/tokens'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { requestOtp, verifyOtp } from '../../shared/api/authApi'
import { errorMessage } from '../../shared/api/client'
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
  // Bumped on every resend so the SMS listener below re-arms for the new code.
  const [smsRound, setSmsRound] = useState(0)
  const [devCode, setDevCode] = useState<string | null>(
    (loc.state as { devCode?: string | null } | null)?.devCode ?? null,
  )
  // Where to land after verifying: whatever the guard was protecting, else home.
  const from = (loc.state as { from?: string } | null)?.from ?? '/welcome'

  useDocumentTitle('کد تأیید')

  // No phone at all (direct nav, or a cleared session) → back to phone entry.
  // The number itself survives a refresh via sessionStorage, so this now only
  // fires when there genuinely is nothing in flight.
  useEffect(() => {
    if (!phone) nav('/phone', { replace: true })
  }, [phone, nav])

  // Android Chrome (and so the TWA) never offers the code from
  // autocomplete="one-time-code" alone: it needs the WebOTP API, and an SMS
  // whose last line is `@app.pandrabot.ir #<code>` (set on the FarazSMS pattern).
  // Chrome then asks once and fills the code in. Elsewhere this is a no-op.
  useEffect(() => {
    if (!('OTPCredential' in window)) return
    const ac = new AbortController()
    navigator.credentials
      .get({ otp: { transport: ['sms'] }, signal: ac.signal } as CredentialRequestOptions)
      .then((cred) => {
        const sms = (cred as (Credential & { code?: string }) | null)?.code ?? ''
        const value = sms.replace(/\D/g, '').slice(0, CODE_LEN)
        if (value.length < CODE_LEN) return
        setCode(value)
        submit(value)
      })
      // Aborted, refused or timed out: typing the code still works.
      .catch(() => {})
    return () => ac.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [smsRound])

  async function submit(value = code) {
    if (value.length < CODE_LEN || loading) return
    setError('')
    setLoading(true)
    try {
      const res = await verifyOtp(phone, value)
      saveSession(res)
      nav(from, { replace: true })
    } catch (e) {
      setError(errorMessage(e))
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
      setSmsRound((n) => n + 1)
      if (res.dev_code) console.info('DEV OTP code:', res.dev_code)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <AuthMascotCard
      onBack={() => nav('/phone')}
      image={otpMascot}
      imageMb="-5px"
      footer={
        <PrimaryButton
          onClick={() => submit()}
          disabled={loading || code.length < CODE_LEN}
          sx={{ borderRadius: `${tokens.radiusLg}px` }}
        >
          {loading ? <CircularProgress size={24} color="inherit" /> : 'ادامه'}
        </PrimaryButton>
      }
    >
      <Typography variant="h1" sx={{ fontSize: 16, textAlign: 'start', fontWeight: 400, color: tokens.accentStrong, mb: 2.5 ,mt:1 }}>
        کد ارسال شده به شماره{' '}
        <Box component="span" dir="ltr" sx={{ display: 'inline-block' }}>
          {toFa(phone.replace('+98', '0'))}
        </Box>{' '}
        را وارد کنید
      </Typography>

      <OtpInput autoFocus value={code} onChange={setCode} onComplete={(v) => submit(v)} />

      {devCode && (
        <Alert
          severity="info"
          icon={false}
          sx={{ mt: 1, px: 0, fontSize: 13, textAlign: 'start' }}
        >
          کد آزمایشی (حالت توسعه): <b>{toFa(devCode)}</b>
        </Alert>
      )}
      {error && (
        <Alert severity="error" sx={{ mt: 2 }}>
          {error}
        </Alert>
      )}

      <ResendTimer onResend={resend} />
    </AuthMascotCard>
  )
}
