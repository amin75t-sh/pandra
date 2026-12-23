import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Button, Typography, CircularProgress } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BlendIcon, BookmarkCheck02Icon, Chart03Icon } from '@hugeicons/core-free-icons'
import { FIELD_OPTIONS } from './profileOptions'
import { NameField } from './components/NameField'
import { SelectField } from './components/SelectField'
import { ReferralField, type ReferralStatus } from './components/ReferralField'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { AuthMascotCard } from '../../shared/components/AuthMascotCard'
import { tokens } from '../../theme/tokens'
import { updateMe, fetchCapabilities } from '../../shared/api/authApi'
import {
  EMPTY_CAPABILITIES, clearPrimaryCaches, gradeOptions, isPrimaryGrade,
  profilePayload, type PrimaryCapabilities,
} from '../../shared/primary'
import { errorMessage } from '../../shared/api/client'
import { checkReferral, claimReferral } from '../../shared/api/referralApi'
import { pendingReferralCode, clearReferralCode } from '../../shared/referral/referral'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'

const LEVEL_OPTIONS = [
  { value: 'needs_boost', label: 'نیاز به تقویت', description: 'بیشتر درس‌ها برام سختن' },
  { value: 'average', label: 'متوسط', description: 'بعضی درس‌ها قوی، بعضی ضعیف' },
  { value: 'good', label: 'خوب', description: 'بیشتر درس‌ها رو بلدم، ولی جاهایی نیاز به تمرین دارم' },
  { value: 'strong', label: 'قوی', description: 'بیشتر درس‌ها رو به‌خوبی بلدم' },
  { value: 'very_strong', label: 'خیلی قوی', description: 'تقریباً تو همه درس‌ها مسلطم' },
]

const MIN_CODE_LENGTH = 4
const CHECK_DEBOUNCE_MS = 500

/**
 * Learners who tap «کد معرف دارم» out of curiosity sometimes type «ندارم» or
 * dots (`.....`) thinking the open box is required. Treat those as empty so
 * they never hit a 400 or get blocked from completing their profile.
 */
const EMPTY_REFERRAL_PHRASES = new Set(['ندارم', 'کد ندارم', 'کدمعرف ندارم', 'هیچی', 'هیچ', 'none', 'no'])

function normalizedReferralCode(raw: string): string {
  const trimmed = raw.trim()
  if (!trimmed) return ''
  const folded = trimmed.replace(/[\s.،,؛:!؟\-_]+/g, ' ').trim().toLowerCase()
  if (!folded || EMPTY_REFERRAL_PHRASES.has(folded)) return ''
  return trimmed
}

/** Required one-time profile setup shown immediately after OTP verification. */
export function CompleteProfilePage() {
  const nav = useNavigate()
  const { user, setUser } = useAuth()
  const [displayName, setDisplayName] = useState(user?.display_name ?? '')
  const [grade, setGrade] = useState(user?.grade ?? '')
  const [field, setField] = useState(user?.field ?? '')
  const [caps, setCaps] = useState<PrimaryCapabilities>(EMPTY_CAPABILITIES)
  const [capsStatus, setCapsStatus] = useState<'loading' | 'ok' | 'error'>('loading')
  const [level, setLevel] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  // A code saved from a ?ref= link opens the field prefilled.
  const [pendingCode] = useState(() => pendingReferralCode())
  const [refOpen, setRefOpen] = useState(pendingCode != null)
  const [refCode, setRefCode] = useState(pendingCode ?? '')
  const [refStatus, setRefStatus] = useState<ReferralStatus>('idle')
  const checkSeq = useRef(0)

  useDocumentTitle('تکمیل پروفایل')

  /** Checks the trimmed code; stale answers (the user kept typing) are dropped. */
  async function runCheck(code: string): Promise<boolean> {
    const seq = ++checkSeq.current
    setRefStatus('checking')
    try {
      await checkReferral(code)
      if (seq === checkSeq.current) setRefStatus('valid')
      return true
    } catch (cause) {
      if (seq === checkSeq.current) setRefStatus({ error: errorMessage(cause) })
      return false
    }
  }

  function changeRefCode(value: string) {
    checkSeq.current++
    setRefCode(value)
    setRefStatus('idle')
  }

  function closeReferral() {
    checkSeq.current++
    setRefOpen(false)
    setRefCode('')
    setRefStatus('idle')
  }

  // Debounced check while typing (and for the prefilled code).
  useEffect(() => {
    const code = normalizedReferralCode(refCode)
    if (!refOpen || code.length < MIN_CODE_LENGTH) return
    const timer = setTimeout(() => { void runCheck(code) }, CHECK_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [refOpen, refCode])

  function blurRefCode() {
    const code = normalizedReferralCode(refCode)
    if (code.length >= MIN_CODE_LENGTH && refStatus === 'idle') void runCheck(code)
  }

  const loadCapabilities = useCallback(async () => {
    setCapsStatus('loading')
    try {
      setCaps(await fetchCapabilities())
      setCapsStatus('ok')
    } catch {
      // Keep the current profile (including an existing primary grade) usable,
      // but do not invent new primary options while capabilities are unknown.
      setCapsStatus('error')
    }
  }, [])

  useEffect(() => { void loadCapabilities() }, [loadCapabilities])

  const primarySelected = isPrimaryGrade(grade)
  const gradeSelectOptions = gradeOptions(caps, user)
  const canSubmit = [displayName, grade, ...(primarySelected ? [] : [field])]
    .every((value) => value.trim()) && !loading

  async function submit() {
    if (!canSubmit) return
    setLoading(true)
    setError('')
    try {
      // A typed code must be valid; an empty field (or «ندارم»/dots) never blocks.
      const code = refOpen ? normalizedReferralCode(refCode) : ''
      if (code) {
        const ok = refStatus === 'valid' || (code.length >= MIN_CODE_LENGTH && await runCheck(code))
        if (!ok) {
          if (code.length < MIN_CODE_LENGTH) setRefStatus({ error: 'کد معرف معتبر نیست' })
          return
        }
        await claimReferral(code)
      }
      const updated = await updateMe(profilePayload({
        display_name: displayName,
        grade,
        field,
      }))
      setUser(updated)
      clearPrimaryCaches()
      if (code) clearReferralCode()
      nav('/app/home', { replace: true })
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthMascotCard
      footer={
        <>
          {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
          <PrimaryButton
            onClick={submit}
            disabled={!canSubmit}
            sx={{ borderRadius: `${tokens.radiusLg}px` }}
          >
            {loading ? <CircularProgress size={24} color="inherit" /> : ' شروع ! '}
          </PrimaryButton>
        </>
      }
    >
      <Typography variant="h1" sx={{ fontSize: 14, textAlign: 'start', fontWeight: 400, color: tokens.accentStrong, mt: 1 }}>
        اطلاعاتت رو وارد کن تا شروع کنیم
      </Typography>

      {capsStatus === 'error' && (
        <Alert
          severity="warning"
          sx={{ mb: 1 }}
          action={
            <Button size="small" onClick={() => void loadCapabilities()}>
              تلاش مجدد
            </Button>
          }
        >
          دریافت وضعیت پایه‌های دبستان ناموفق بود. پایه‌های موجود فعلاً نمایش داده می‌شوند.
        </Alert>
      )}

      <NameField
        value={displayName}
        onChange={setDisplayName}
        onEnter={submit}
      />

      <SelectField
        label="پایه"
        icon={BlendIcon}
        value={grade}
        onChange={(value) => {
          setGrade(value)
          if (isPrimaryGrade(value)) setField('')
        }}
        options={gradeSelectOptions}
        placeholder="مثال: یازدهم "
      />

      {!primarySelected && (
        <SelectField
          label="رشته"
          icon={BookmarkCheck02Icon}
          value={field}
          onChange={setField}
          options={FIELD_OPTIONS}
          placeholder="مثال: ریاضی "
        />
      )}

      <SelectField
        label="سطح"
        optional
        icon={Chart03Icon}
        value={level}
        onChange={setLevel}
        options={LEVEL_OPTIONS}
        placeholder="مثال: قوی "
      />

      {refOpen ? (
        <ReferralField
          value={refCode}
          onChange={changeRefCode}
          status={refStatus}
          onBlur={blurRefCode}
          onEnter={submit}
          onClose={closeReferral}
        />
      ) : (
        <Button
          variant="text"
          onClick={() => setRefOpen(true)}
          sx={{ mt: 1, px: 0, fontSize: 14, color: tokens.accentStrong, alignSelf: 'flex-start' }}
        >
          🎁 کد معرف دارم (اختیاری)
        </Button>
      )}
    </AuthMascotCard>
  )
}
