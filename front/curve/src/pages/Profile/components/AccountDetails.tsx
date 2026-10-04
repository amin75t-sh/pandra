import { useState } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { BlendIcon, BookmarkCheck02Icon } from '@hugeicons/core-free-icons'
import { Card } from '../../../shared/components/Card'
import { PrimaryButton } from '../../../shared/components/PrimaryButton'
import { useToast } from '../../../shared/components/Toast'
import { useAuth } from '../../../shared/hooks/useAuth'
import { updateMe } from '../../../shared/api/authApi'
import { errorMessage } from '../../../shared/api/client'
import { NameField } from '../../CompleteProfile/components/NameField'
import { SelectField } from '../../CompleteProfile/components/SelectField'
import { GRADE_OPTIONS, FIELD_OPTIONS } from '../../CompleteProfile/profileOptions'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'

/** Jalali "member since" date; empty when the server didn't send one. */
function joinedLabel(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso.endsWith('Z') || /[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`)
  if (Number.isNaN(d.getTime())) return ''
  return new Intl.DateTimeFormat('fa-IR-u-ca-persian', { dateStyle: 'long' }).format(d)
}

function DetailRow({ label, value }: { label: string; value: string }) {
  return (
    <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: '12px', py: '10px', borderBottom: `1px solid ${tokens.border}`, '&:last-of-type': { borderBottom: 'none' } }}>
      <Typography sx={{ fontSize: 13, color: tokens.muted }}>{label}</Typography>
      <Typography sx={{ fontSize: 13, fontWeight: 600, color: tokens.fg, direction: 'rtl' }}>{value || '—'}</Typography>
    </Box>
  )
}

/**
 * Account details card for Settings: name, phone, grade, field and join date.
 * Name/grade/field are editable through the same `PATCH /api/auth/me` the
 * complete-profile step uses; the phone is the login identity so it is read-only.
 */
export function AccountDetails() {
  const { user, setUser } = useAuth()
  const toast = useToast()
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [displayName, setDisplayName] = useState('')
  const [grade, setGrade] = useState('')
  const [field, setField] = useState('')

  if (!user) return null

  const canSave = [displayName, grade, field].every((v) => v.trim()) && !saving

  function startEdit() {
    setDisplayName(user?.display_name ?? '')
    setGrade(user?.grade ?? '')
    setField(user?.field ?? '')
    setEditing(true)
  }

  async function save() {
    if (!canSave) return
    setSaving(true)
    try {
      setUser(await updateMe({ display_name: displayName.trim(), grade: grade.trim(), field: field.trim() }))
      setEditing(false)
    } catch (e) {
      toast.showRetry(errorMessage(e, 'ذخیرهٔ اطلاعات حساب ناموفق بود.'), () => void save())
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card p="12px 14px" surface={tokens.surface} sx={{ mb: '20px', borderRadius: '18px' }}>
      {editing ? (
        <>
          <NameField value={displayName} onChange={setDisplayName} onEnter={() => void save()} />
          <SelectField label="پایه" icon={BlendIcon} value={grade} onChange={setGrade} options={GRADE_OPTIONS} placeholder="مثال: یازدهم" />
          <SelectField label="رشته" icon={BookmarkCheck02Icon} value={field} onChange={setField} options={FIELD_OPTIONS} placeholder="مثال: ریاضی" />
          <Box sx={{ display: 'flex', gap: '8px', mt: 2 }}>
            <PrimaryButton onClick={() => void save()} disabled={!canSave}>
              {saving ? <CircularProgress size={20} color="inherit" /> : 'ذخیره'}
            </PrimaryButton>
            <Box
              component="button"
              type="button"
              onClick={() => setEditing(false)}
              disabled={saving}
              sx={{ flex: 'none', px: 3, border: `1px solid ${tokens.border}`, borderRadius: '9999px', bgcolor: 'transparent', color: tokens.muted, fontFamily: 'inherit', fontSize: 14, cursor: 'pointer' }}
            >
              انصراف
            </Box>
          </Box>
        </>
      ) : (
        <>
          <DetailRow label="نام" value={user.display_name ?? ''} />
          <DetailRow label="شماره موبایل" value={toFa(user.phone)} />
          <DetailRow label="پایه" value={user.grade ?? ''} />
          <DetailRow label="رشته" value={user.field ?? ''} />
          <DetailRow label="تاریخ عضویت" value={joinedLabel(user.created_at)} />
          <Box
            component="button"
            type="button"
            onClick={startEdit}
            sx={{ mt: '8px', width: '100%', height: 36, border: `1px solid ${tokens.primaryLow}`, borderRadius: '9999px', bgcolor: 'transparent', color: tokens.accent, fontFamily: 'inherit', fontSize: 13, cursor: 'pointer' }}
          >
            ویرایش اطلاعات
          </Box>
        </>
      )}
    </Card>
  )
}
