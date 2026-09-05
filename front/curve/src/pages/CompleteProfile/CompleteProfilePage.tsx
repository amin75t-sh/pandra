import { useState } from 'react'
import { Alert, Typography, CircularProgress } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BlendIcon, BookmarkCheck02Icon, Chart03Icon } from '@hugeicons/core-free-icons'
import { NameField } from './components/NameField'
import { SelectField } from './components/SelectField'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { AuthMascotCard } from '../../shared/components/AuthMascotCard'
import { tokens } from '../../theme/tokens'
import { updateMe } from '../../shared/api/authApi'
import { errorMessage } from '../../shared/api/client'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'

const GRADE_OPTIONS = [
  { value: 'دهم', label: 'دهم' },
  { value: 'یازدهم', label: 'یازدهم' },
  { value: 'دوازدهم', label: 'دوازدهم' },
]

const FIELD_OPTIONS = [
  { value: 'ریاضی و فیزیک', label: 'ریاضی و فیزیک' },
  { value: 'علوم تجربی', label: 'علوم تجربی' },
  { value: 'علوم انسانی', label: 'علوم انسانی' },
]

const LEVEL_OPTIONS = [
  { value: 'needs_boost', label: 'نیاز به تقویت', description: 'بیشتر درس‌ها برام سختن' },
  { value: 'average', label: 'متوسط', description: 'بعضی درس‌ها قوی، بعضی ضعیف' },
  { value: 'good', label: 'خوب', description: 'بیشتر درس‌ها رو بلدم، ولی جاهایی نیاز به تمرین دارم' },
  { value: 'strong', label: 'قوی', description: 'بیشتر درس‌ها رو به‌خوبی بلدم' },
  { value: 'very_strong', label: 'خیلی قوی', description: 'تقریباً تو همه درس‌ها مسلطم' },
]

/** Required one-time profile setup shown immediately after OTP verification. */
export function CompleteProfilePage() {
  const nav = useNavigate()
  const { user, setUser } = useAuth()
  const [displayName, setDisplayName] = useState(user?.display_name ?? '')
  const [grade, setGrade] = useState(user?.grade ?? '')
  const [field, setField] = useState(user?.field ?? '')
  const [level, setLevel] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useDocumentTitle('تکمیل پروفایل')

  const canSubmit = [displayName, grade, field].every((value) => value.trim()) && !loading

  async function submit() {
    if (!canSubmit) return
    setLoading(true)
    setError('')
    try {
      const updated = await updateMe({
        display_name: displayName.trim(),
        grade: grade.trim(),
        field: field.trim(),
      })
      setUser(updated)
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
      <Typography variant="h1" sx={{ fontSize: 14, textAlign: 'left', fontWeight: 400, color: tokens.accentStrong, mt: 1 }}>
        اطلاعاتت رو وارد کن تا شروع کنیم
      </Typography>

      <NameField
        value={displayName}
        onChange={setDisplayName}
        onEnter={submit}
      />

      <SelectField
        label="پایه"
        icon={BlendIcon}
        value={grade}
        onChange={setGrade}
        options={GRADE_OPTIONS}
        placeholder="مثال: یازدهم "
      />

      <SelectField
        label="رشته"
        icon={BookmarkCheck02Icon}
        value={field}
        onChange={setField}
        options={FIELD_OPTIONS}
        placeholder="مثال: ریاضی "
      />

      <SelectField
        label="سطح"
        optional
        icon={Chart03Icon}
        value={level}
        onChange={setLevel}
        options={LEVEL_OPTIONS}
        placeholder="مثال: قوی "
      />
    </AuthMascotCard>
  )
}
