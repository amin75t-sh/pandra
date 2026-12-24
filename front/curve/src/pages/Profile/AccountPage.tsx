import { useCallback, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Box, CircularProgress, Dialog, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { HugeiconsIcon } from '@hugeicons/react'
import type { IconSvgElement } from '@hugeicons/react'
import {
  BlendIcon,
  BookmarkCheck02Icon,
  Calendar03Icon,
  Camera01Icon,
  PencilEdit02Icon,
  SmartPhone01Icon,
  SquareLock02Icon,
  UserIcon,
} from '@hugeicons/core-free-icons'
import { BackHeader } from '../../shared/components/AppHeader'
import { DangerButton, PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { useToast } from '../../shared/components/Toast'
import { useAsync } from '../../shared/hooks/useAsync'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { getSettings } from '../../shared/api/accountApi'
import { fetchCapabilities, updateMe } from '../../shared/api/authApi'
import {
  EMPTY_CAPABILITIES, gradeOptions, isPrimaryGrade,
  isPrimaryUser, saveProfileWithCachePolicy,
} from '../../shared/primary'
import { errorMessage } from '../../shared/api/client'
import { NameField } from '../CompleteProfile/components/NameField'
import { SelectField } from '../CompleteProfile/components/SelectField'
import { FIELD_OPTIONS } from '../CompleteProfile/profileOptions'
import { avatarByIdOrDefault } from './personalizationCatalog'
import { tokens } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'

/** Jalali "member since" date; empty when the server didn't send one. */
function joinedLabel(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso.endsWith('Z') || /[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`)
  if (Number.isNaN(d.getTime())) return ''
  return new Intl.DateTimeFormat('fa-IR-u-ca-persian', { dateStyle: 'long' }).format(d)
}

/** Start-aligned group caption with an optional trailing action. */
function GroupTitle({ children, action }: { children: string; action?: ReactNode }) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', minHeight: 28, px: '4px', mb: '8px' }}>
      <Typography component="h2" sx={{ m: 0, fontSize: 13, fontWeight: 600, color: tokens.muted }}>
        {children}
      </Typography>
      {action}
    </Box>
  )
}

/** Inset grouped list surface — rows are separated by hairlines, not gaps. */
function Group({ children }: { children: ReactNode }) {
  return (
    <Box
      sx={{
        mb: '24px',
        border: `1px solid ${tokens.border}`,
        borderRadius: `${tokens.radius}px`,
        bgcolor: tokens.surface,
        overflow: 'hidden',
      }}
    >
      {children}
    </Box>
  )
}

/** One read-only field: icon badge, caption over value, optional trailing glyph. */
function InfoRow({ icon, label, value, trailing, ltr }: { icon: IconSvgElement; label: string; value: string; trailing?: ReactNode; ltr?: boolean }) {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: '12px',
        minHeight: 64,
        px: '14px',
        '& + &': { borderTop: `1px solid ${tokens.border}` },
      }}
    >
      <Box sx={{ width: 36, height: 36, flex: 'none', display: 'grid', placeItems: 'center', borderRadius: '9999px', bgcolor: tokens.accentPale }}>
        <HugeiconsIcon icon={icon} size={18} color={tokens.accent} />
      </Box>
      <Box sx={{ minWidth: 0, flex: 1 }}>
        <Typography sx={{ fontSize: 12, lineHeight: '18px', color: tokens.muted }}>{label}</Typography>
        <Typography
          sx={{
            fontSize: 14,
            fontWeight: 600,
            lineHeight: '22px',
            color: value ? tokens.fg : tokens.faint,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {value ? (ltr ? <bdi dir="ltr">{value}</bdi> : value) : 'ثبت نشده'}
        </Typography>
      </Box>
      {trailing}
    </Box>
  )
}

/**
 * Account screen (Settings → حساب کاربری): shows who the learner is and lets
 * them edit name/grade/field through the same `PATCH /api/auth/me` the
 * complete-profile step uses. The phone is the login identity, so it stays
 * read-only; the avatar is chosen on the personalization screen.
 */
export function AccountPage() {
  const nav = useNavigate()
  const toast = useToast()
  const { user, setUser } = useAuth()
  useDocumentTitle('حساب کاربری')

  // The avatar is decoration — the page renders from `user` straight away and
  // falls back to the default avatar while this loads or if it fails.
  const settingsRes = useAsync(useCallback(() => getSettings(), []), {
    fallbackMessage: 'دریافت آواتار ناموفق بود.',
  })
  const capsRes = useAsync(useCallback(() => fetchCapabilities(), []), {
    fallbackMessage: 'دریافت وضعیت پایه‌های دبستان ناموفق بود.',
  })
  const caps = capsRes.data ?? EMPTY_CAPABILITIES
  const avatar = avatarByIdOrDefault(settingsRes.data?.avatarId)

  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [confirmDiscard, setConfirmDiscard] = useState(false)
  const [displayName, setDisplayName] = useState('')
  const [grade, setGrade] = useState('')
  const [field, setField] = useState('')

  if (!user) return null

  const draft = { display_name: displayName.trim(), grade: grade.trim(), field: field.trim() }
  const primarySelected = isPrimaryGrade(draft.grade)
  const dirty =
    draft.display_name !== (user.display_name ?? '') ||
    draft.grade !== (user.grade ?? '') ||
    (primarySelected ? (user.field ?? '') !== '' : draft.field !== (user.field ?? ''))
  const complete = Boolean(draft.display_name && draft.grade) && (primarySelected || Boolean(draft.field))
  const canSave = editing && dirty && complete && !saving

  function startEdit() {
    setDisplayName(user?.display_name ?? '')
    setGrade(user?.grade ?? '')
    setField(user?.field ?? '')
    setEditing(true)
  }

  /** Leaves edit mode, asking first if there are unsaved changes. */
  function requestExit() {
    if (dirty) setConfirmDiscard(true)
    else setEditing(false)
  }

  async function save() {
    if (!canSave) return
    setSaving(true)
    const previous = user
    try {
      // Cache clearing happens inside the policy only after the confirmed
      // server profile shows an actual account or grade change.
      const result = await saveProfileWithCachePolicy(previous, draft, updateMe)
      setUser(result.user)
      setEditing(false)
      toast.show('اطلاعات حساب ذخیره شد')
    } catch (e) {
      toast.showRetry(errorMessage(e, 'ذخیرهٔ اطلاعات حساب ناموفق بود.'), () => void save())
    } finally {
      setSaving(false)
    }
  }

  const name = user.display_name || 'کاربر پاندرابات'
  const studyLine = [user.grade, user.field].filter(Boolean).join('، ')
  const joined = joinedLabel(user.created_at)

  return (
    <Box className="ta-account-page" sx={{ pb: '24px' }}>
      <BackHeader
        title={editing ? 'ویرایش اطلاعات' : 'حساب کاربری'}
        onBack={() => (editing ? requestExit() : nav('/app/profile/settings'))}
      />

      {/* ── Identity ─────────────────────────────────────────────────── */}
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center', mb: '24px' }}>
        <Box sx={{ position: 'relative', width: 96, height: 96, mb: '12px' }}>
          <Box
            sx={{
              width: '100%',
              height: '100%',
              borderRadius: '9999px',
              overflow: 'hidden',
              bgcolor: tokens.accentPale,
              boxShadow: `0 0 0 3px ${tokens.bg}, 0 0 0 5px ${tokens.primary3}`,
            }}
          >
            <Box component="img" src={avatar.image} alt="" sx={{ width: '100%', height: '100%', objectFit: 'cover' }} />
          </Box>
          <Box
            component="button"
            type="button"
            aria-label="تغییر آواتار"
            onClick={() => nav('/app/profile/personalize')}
            sx={{
              position: 'absolute',
              insetInlineEnd: -2,
              bottom: -2,
              width: 32,
              height: 32,
              display: 'grid',
              placeItems: 'center',
              p: 0,
              border: `2px solid ${tokens.bg}`,
              borderRadius: '9999px',
              bgcolor: tokens.primary2,
              cursor: 'pointer',
              '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2 },
            }}
          >
            <HugeiconsIcon icon={Camera01Icon} size={16} color={tokens.accentOn} />
          </Box>
        </Box>

        <Typography component="p" sx={{ m: 0, fontSize: 18, fontWeight: 800, lineHeight: '28px', color: tokens.fg, overflowWrap: 'anywhere' }}>
          {name}
        </Typography>
        <Typography dir="ltr" sx={{ mt: '2px', fontSize: 13, lineHeight: '20px', color: tokens.muted }}>
          {toFa(user.phone)}
        </Typography>
        {studyLine && (
          <Box
            sx={{
              mt: '10px',
              px: '12px',
              height: 26,
              display: 'inline-flex',
              alignItems: 'center',
              borderRadius: '9999px',
              bgcolor: tokens.accentPale,
              color: tokens.accentStrong,
              fontSize: 12,
              fontWeight: 600,
            }}
          >
            {studyLine}
          </Box>
        )}
      </Box>

      {editing ? (
        /* ── Edit form ──────────────────────────────────────────────── */
        <Box
          component="form"
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <GroupTitle>اطلاعات شخصی</GroupTitle>
          <Box sx={{ mb: '24px', p: '4px 14px 16px', border: `1px solid ${tokens.border}`, borderRadius: `${tokens.radius}px`, bgcolor: tokens.surface }}>
            <NameField
              label="نام نمایشی"
              placeholder="نامی که پاندرابات صدات کنه"
              value={displayName}
              onChange={setDisplayName}
              onEnter={() => void save()}
            />
            {capsRes.error && (
              <Alert
                severity="warning"
                sx={{ mt: 1 }}
                action={
                  <SecondaryButton onClick={() => void capsRes.reload()}>
                    تلاش مجدد
                  </SecondaryButton>
                }
              >
                دریافت وضعیت پایه‌های دبستان ناموفق بود. پایه‌های موجود فعلاً نمایش داده می‌شوند.
              </Alert>
            )}
            <SelectField
              label="پایه"
              icon={BlendIcon}
              value={grade}
              onChange={(value) => {
                setGrade(value)
                if (isPrimaryGrade(value)) setField('')
              }}
              options={gradeOptions(caps, user)}
              placeholder="پایه را انتخاب کن"
            />
            {!primarySelected && (
              <SelectField label="رشته" icon={BookmarkCheck02Icon} value={field} onChange={setField} options={FIELD_OPTIONS} placeholder="رشته را انتخاب کن" />
            )}
          </Box>

          <Box sx={{ display: 'grid', gap: '8px' }}>
            <PrimaryButton type="submit" disabled={!canSave}>
              {saving ? <CircularProgress size={22} color="inherit" /> : 'ذخیره تغییرات'}
            </PrimaryButton>
            <SecondaryButton disabled={saving} onClick={() => requestExit()}>
              انصراف
            </SecondaryButton>
          </Box>
        </Box>
      ) : (
        <>
          {/* ── Personal info ────────────────────────────────────────── */}
          <GroupTitle
            action={
              <Box
                component="button"
                type="button"
                onClick={startEdit}
                // A filled 40px pill: the 28px pale one read as a label and
                // was reported as hard to find and to tap.
                sx={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  minHeight: 40,
                  px: '16px',
                  border: 0,
                  borderRadius: '9999px',
                  bgcolor: tokens.tealDark,
                  color: tokens.accentOn,
                  fontFamily: 'inherit',
                  fontSize: 13.5,
                  fontWeight: 800,
                  cursor: 'pointer',
                  boxShadow: '0 4px 12px rgba(15, 118, 110, 0.22)',
                  transition: 'transform .15s ease',
                  '&:active': { transform: 'scale(.97)' },
                  '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2 },
                }}
              >
                <HugeiconsIcon icon={PencilEdit02Icon} size={17} color="currentColor" />
                ویرایش اطلاعات
              </Box>
            }
          >
            اطلاعات شخصی
          </GroupTitle>
          <Group>
            <InfoRow icon={UserIcon} label="نام نمایشی" value={user.display_name ?? ''} />
            <InfoRow icon={BlendIcon} label="پایه" value={user.grade ?? ''} />
            {!isPrimaryUser(user) && (
              <InfoRow icon={BookmarkCheck02Icon} label="رشته" value={user.field ?? ''} />
            )}
          </Group>

          {/* ── Login identity ───────────────────────────────────────── */}
          <GroupTitle>اطلاعات ورود</GroupTitle>
          <Group>
            <InfoRow
              icon={SmartPhone01Icon}
              label="شماره موبایل"
              value={toFa(user.phone)}
              ltr
              trailing={<HugeiconsIcon icon={SquareLock02Icon} size={16} color={tokens.faint} />}
            />
            <InfoRow icon={Calendar03Icon} label="تاریخ عضویت" value={joined} />
          </Group>
          <Typography sx={{ mt: '-16px', px: '4px', fontSize: 12, lineHeight: '20px', color: tokens.faint }}>
            شماره موبایل شناسهٔ ورود شماست و قابل تغییر نیست.
          </Typography>
        </>
      )}

      <Dialog
        open={confirmDiscard}
        onClose={() => setConfirmDiscard(false)}
        slotProps={{ paper: { sx: { borderRadius: '22px', p: '24px 20px', maxWidth: 320, textAlign: 'center', bgcolor: tokens.bg } } }}
      >
        <Typography component="h2" sx={{ m: 0, fontSize: 17, fontWeight: 800 }}>
          تغییرات ذخیره نشده
        </Typography>
        <Typography sx={{ mt: '8px', mb: '18px', fontSize: 13, color: tokens.muted, lineHeight: 1.9 }}>
          تغییراتی که دادی هنوز ذخیره نشده. بدون ذخیره خارج می‌شوی؟
        </Typography>
        <Box sx={{ display: 'grid', gap: '8px' }}>
          <DangerButton
            onClick={() => {
              setConfirmDiscard(false)
              setEditing(false)
            }}
          >
            خروج بدون ذخیره
          </DangerButton>
          <SecondaryButton onClick={() => setConfirmDiscard(false)}>ادامه ویرایش</SecondaryButton>
        </Box>
      </Dialog>
    </Box>
  )
}
