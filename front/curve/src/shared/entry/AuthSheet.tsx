import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { useBlocker } from 'react-router-dom'
import { Drawer } from '@mui/material'
import { CheckCircle2, FileText, X } from 'lucide-react'
import { sheetPaper } from './sheetPaper'
import { normalizePhone } from '../../utils/phone'
import { toFa } from '../../utils/faDigits'
import { FIELD_OPTIONS } from '../../pages/CompleteProfile/profileOptions'
import { gradeChoices } from '../../pages/Home/homeActions'
import { OtpInput } from '../../pages/Otp/components/OtpInput'
import { ResendTimer } from '../../pages/Otp/components/ResendTimer'
import {
  fetchCapabilities,
  fetchMe,
  registerGradeInterest,
  requestOtp,
  updateMe,
  verifyOtp,
  type GradeChoice,
} from '../api/authApi'
import { errorMessage } from '../api/client'
import { trackEvent } from '../api/analyticsApi'
import { checkReferral, claimReferral } from '../api/referralApi'
import { pendingReferralCode, clearReferralCode } from '../referral/referral'
import { useAuth } from '../hooks/useAuth'
import { saveProfileWithCachePolicy } from '../primary'
import { activeVisit } from './visit'
import { useEntry } from './entryContext'
import s from './Sheet.module.css'

export function AuthSheet({ preview }: { preview?: string }) {
  const { token, user, saveSession, setUser } = useAuth()
  const { draft, intent, request } = useEntry()
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [name, setName] = useState(user?.display_name || '')
  const [field, setField] = useState('')
  const [referral, setReferral] = useState(() => pendingReferralCode() || '')
  const viewed = useRef(false)
  const [loadingGrades, setLoadingGrades] = useState(false)
  const [grades, setGrades] = useState<GradeChoice[]>()
  const [selected, select] = useState<number>()
  const [registered, setRegistered] = useState<number>()
  const [reload, retry] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const alive = useRef(true)
  const blocker = useBlocker(({ historyAction }) => historyAction === 'POP')
  useEffect(() => {
    if (blocker.state === 'blocked') {
      blocker.reset()
      request()
    }
  }, [blocker, request])
  const grade = grades?.find((g) => g.grade === selected)
  const step = token ? (user ? 'profile' : 'retry') : attempt ? 'otp' : 'phone'
  const send = intent?.kind === 'send'
  const title =
    step === 'phone'
      ? send
        ? 'بریم سؤالت رو حل کنیم!'
        : 'ورود و ثبت‌نام'
      : step === 'otp'
        ? 'کد تأیید رو وارد کن'
        : step === 'retry'
          ? 'حسابت بارگذاری نشد'
          : 'یکم از خودت بگو'
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  useEffect(() => {
    if (step !== 'profile') return
    let ignore = false
    setError('')
    setLoadingGrades(true)
    if (!viewed.current) trackEvent('profile_viewed')
    viewed.current = true
    fetchCapabilities()
      .then((data) => {
        if (!data.grades?.length) throw Error()
        if (!ignore) setGrades(gradeChoices(data))
      })
      .catch(() => {
        if (!ignore) setError('وضعیت پایه‌ها دریافت نشد.')
      })
      .finally(() => {
        if (!ignore) setLoadingGrades(false)
      })
    return () => {
      ignore = true
    }
  }, [step, reload])

  async function submit(value = code, resend = false) {
    if (lock.current || loadingGrades) return
    lock.current = true
    setBusy(true)
    setError('')
    try {
      if (step === 'retry') {
        const account = await fetchMe()
        if (alive.current) setUser(account)
      } else if (step === 'phone' || resend) {
        const mobile = normalizePhone(phone)
        if (!mobile) return setError('شماره موبایل رو درست وارد کن.')
        await requestOtp(mobile)
        setCode('')
        setAttempt((n) => n + 1)
      } else if (step === 'otp') {
        if (value.length !== 5) return
        const result = await verifyOtp(normalizePhone(phone)!, value, activeVisit()?.token)
        if (!alive.current) return
        setName(result.user.display_name ?? '')
        if (result.user.is_complete) clearReferralCode()
        saveSession(result)
      } else if (!grades || grade?.state === 'retry') {
        retry((n) => n + 1)
      } else if (grade?.state === 'interest') {
        await registerGradeInterest(grade.grade)
        setRegistered(grade.grade)
      } else if (grade && name.trim() && (!grade.requires_field || field)) {
        const invite = referral.trim()
        if (invite) {
          await checkReferral(invite)
          if (!alive.current) return
          await claimReferral(invite)
        }
        if (!alive.current) return
        const updated = await saveProfileWithCachePolicy(
          user,
          {
            display_name: name.trim(),
            grade: grade.label,
            field: grade.requires_field ? field : null,
          },
          updateMe,
        )
        if (!alive.current) return
        clearReferralCode()
        setUser(updated.user)
      }
    } catch (e) {
      if (step === 'otp') {
        setCode('')
        document.querySelector<HTMLInputElement>('input[autocomplete=one-time-code]')?.focus()
      }
      setError(errorMessage(e))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  const submitSms = useEffectEvent((sms: string) => void submit(sms))
  useEffect(() => {
    if (step !== 'otp' || !('OTPCredential' in window)) return
    const ac = new AbortController()
    void navigator.credentials
      .get({ otp: { transport: ['sms'] }, signal: ac.signal } as CredentialRequestOptions)
      .then((result) => {
        const sms = (result as { code?: string } | null)?.code
        if (!ac.signal.aborted && sms?.length === 5) {
          setCode(sms)
          submitSms(sms)
        }
      })
      .catch(() => {})
    return () => ac.abort()
  }, [step, attempt])

  const retrying = step === 'retry' || (step === 'profile' && (!grades || grade?.state === 'retry'))
  const interest = grade?.state === 'interest'
  const done = interest && registered === selected
  return (
    <Drawer
      anchor="bottom"
      open
      onClose={() => request()}
      slotProps={{ paper: { sx: sheetPaper, role: 'dialog', 'aria-labelledby': 'entry-title' } }}
    >
      <form
        className={s.sheet}
        onSubmit={(e) => {
          e.preventDefault()
          if (done) select(undefined)
          else void submit()
        }}
      >
        <div className={s.handle} />
        <header>
          <h2 id="entry-title">{title}</h2>
          <button type="button" aria-label="بستن" onClick={() => request()}>
            <X size={21} />
          </button>
        </header>
        {send && step !== 'profile' && (
          <div className={s.preview}>
            {preview ? <img src={preview} alt="عکس سؤال" /> : <FileText size={22} />}
            <div>
              <strong>{preview ? 'عکست آماده‌ست' : 'سؤالت آماده‌ست'}</strong>
              <span>{draft.text || 'بعد از ورود، همین‌جا برات حلش می‌کنم.'}</span>
            </div>
          </div>
        )}
        {step === 'phone' && (
          <label>
            شماره موبایل
            <input
              type="tel"
              inputMode="tel"
              dir="ltr"
              autoComplete="tel"
              placeholder="0912 345 6789"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              required
            />
          </label>
        )}
        {step === 'otp' && (
          <>
            <div>
              کد ۵ رقمی به <bdi>{toFa(phone)}</bdi> فرستاده شد.{' '}
              <button
                className={s.link}
                disabled={busy}
                type="button"
                onClick={() => {
                  setAttempt(0)
                  setError('')
                }}
              >
                تغییر شماره
              </button>
            </div>
            <OtpInput autoFocus value={code} onChange={setCode} onComplete={(v) => void submit(v)} />
            <ResendTimer key={attempt} onResend={() => void submit('', true)} />
          </>
        )}
        {step === 'profile' && (
          <>
            <label>
              چی صدات کنم؟
              <input
                maxLength={50}
                autoComplete="given-name"
                placeholder="اسمت"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <strong>کلاس چندمی؟</strong>
            <div className={s.grades}>
              {grades?.map((g) => (
                <button
                  key={g.grade}
                  type="button"
                  aria-pressed={selected === g.grade}
                  onClick={() => {
                    select(g.grade)
                    setError('')
                    trackEvent('grade_selected', { meta: { grade: g.grade } })
                  }}
                >
                  {g.label}
                  {g.state !== 'available' && (
                    <small>{g.state === 'retry' ? 'بررسی دوباره' : 'به‌زودی'}</small>
                  )}
                </button>
              ))}
            </div>
            {interest && (
              <div className={s.preview}>
                {done && <CheckCircle2 />}
                {done
                  ? 'ثبت شد. وقتی آماده شد خبرت می‌کنیم.'
                  : 'کتاب‌های پایهٔ ' + grade.label + ' هنوز آماده نیستن.'}
              </div>
            )}
            {grade?.state === 'available' && (
              <>
                {grade.requires_field && (
                  <label>
                    رشته
                    <select value={field} onChange={(e) => setField(e.target.value)} required>
                      <option value="">انتخاب رشته</option>
                      {FIELD_OPTIONS.map((f) => (
                        <option key={f.value}>{f.label}</option>
                      ))}
                    </select>
                  </label>
                )}
                <details open={Boolean(referral)}>
                  <summary>کد معرف (اختیاری)</summary>
                  <input
                    aria-label="کد معرف"
                    dir="ltr"
                    value={referral}
                    onChange={(e) => setReferral(e.target.value)}
                  />
                </details>
              </>
            )}
          </>
        )}
        {error && (
          <div className={s.error} role="alert">
            {error}
          </div>
        )}
        <button
          className={s.primary}
          type="submit"
          disabled={
            busy ||
            loadingGrades ||
            (step === 'otp' && code.length !== 5) ||
            (step === 'profile' &&
              !retrying &&
              !interest &&
              (!grade || !name.trim() || (grade.requires_field && !field)))
          }
        >
          {busy || loadingGrades
            ? 'چند لحظه…'
            : retrying
              ? 'تلاش دوباره'
              : step === 'phone'
                ? 'دریافت کد تأیید'
                : step === 'otp'
                  ? 'تأیید کد'
                  : done
                    ? 'برگشت به پایه‌ها'
                    : interest
                      ? 'خبرم کن'
                      : 'ادامه'}
        </button>
      </form>
    </Drawer>
  )
}
