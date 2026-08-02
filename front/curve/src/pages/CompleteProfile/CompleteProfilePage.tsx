import { useState } from 'react'
import { Alert, Box, CircularProgress, TextField, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { updateMe } from '../../shared/api/authApi'
import { errorMessage } from '../../shared/api/client'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'

/** Required one-time profile setup shown immediately after OTP verification. */
export function CompleteProfilePage() {
  const nav = useNavigate()
  const { user, setUser } = useAuth()
  const [displayName, setDisplayName] = useState(user?.display_name ?? '')
  const [grade, setGrade] = useState(user?.grade ?? '')
  const [field, setField] = useState(user?.field ?? '')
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
    <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', p: 3, pt: 6 }}>
      <Box sx={{ mb: 4 }}>
        <Typography variant="h1" sx={{ fontSize: 26, mb: 1 }}>
          پروفایلت رو کامل کن
        </Typography>
        <Typography sx={{ color: 'text.secondary' }}>
          برای اینکه مسیر یادگیری مناسب خودت را ببینی، این سه مورد را وارد کن.
        </Typography>
      </Box>

      <Box component="form" onSubmit={(event) => { event.preventDefault(); void submit() }} sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        <TextField
          label="نام و نام خانوادگی"
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
          autoComplete="name"
          autoFocus
          fullWidth
          slotProps={{ htmlInput: { maxLength: 80 } }}
        />
        <TextField
          label="پایه تحصیلی"
          value={grade}
          onChange={(event) => setGrade(event.target.value)}
          placeholder="مثلاً یازدهم"
          fullWidth
          slotProps={{ htmlInput: { maxLength: 40 } }}
        />
        <TextField
          label="رشته تحصیلی"
          value={field}
          onChange={(event) => setField(event.target.value)}
          placeholder="مثلاً ریاضی و فیزیک"
          fullWidth
          slotProps={{ htmlInput: { maxLength: 40 } }}
        />

        {error && <Alert severity="error">{error}</Alert>}

        <Box sx={{ mt: 2 }}>
          <PrimaryButton type="submit" disabled={!canSubmit}>
            {loading ? <CircularProgress size={24} color="inherit" /> : 'ذخیره و ادامه'}
          </PrimaryButton>
        </Box>
      </Box>
    </Box>
  )
}
