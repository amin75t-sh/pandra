import { useCallback, useEffect, useState } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useToast } from '../../shared/components/Toast'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useUserProgress } from '../../shared/context/ProgressProvider'
import { errorMessage } from '../../shared/api/client'
import { getSettings, updateSettings } from '../../shared/api/accountApi'
import { toFa } from '../../utils/faDigits'
import pandaCoin from '../../assets/panda-coin.png'
import { AVATAR_OPTIONS, DEFAULT_AVATAR_ID } from './personalizationCatalog'
import type { AvatarOption } from './personalizationCatalog'

const DISPLAY_AVATARS = AVATAR_OPTIONS.flatMap((_, index, all) =>
  index % 3 === 0 ? all.slice(index, index + 3).reverse() : [],
)

function PriceGlyph({ avatar }: { avatar: AvatarOption }) {
  if (avatar.priceGlyph === 'flame') {
    return <AppIcon name="flame" sx={{ color: tokens.errorLight, '& svg': { width: 16, height: 16 } }} />
  }

  return <Box component="img" src={pandaCoin} alt="" sx={{ width: 16, height: 16 }} />
}

export function PersonalizationPage() {
  const nav = useNavigate()
  const toast = useToast()
  const { progress, loading } = useUserProgress()
  const settingsRes = useAsync(useCallback(() => getSettings(), []), {
    fallbackMessage: 'دریافت آواتار ناموفق بود.',
  })
  const [selectedId, setSelectedId] = useState(DEFAULT_AVATAR_ID)
  const [saving, setSaving] = useState(false)
  const totalXp = progress?.totalXp ?? 0
  useDocumentTitle('شخصی‌سازی')

  useEffect(() => {
    if (settingsRes.data) setSelectedId(settingsRes.data.avatarId)
  }, [settingsRes.data])

  async function chooseAvatar(avatar: AvatarOption) {
    const available = avatar.price === 0 || totalXp >= avatar.price || selectedId === avatar.id
    if (!available || selectedId === avatar.id || saving) return
    const previous = selectedId
    setSelectedId(avatar.id)   // optimistic
    setSaving(true)
    try {
      await updateSettings({ avatarId: avatar.id })
      toast.show('آواتار پروفایل انتخاب شد')
    } catch (e) {
      setSelectedId(previous)  // roll back to what the server still has
      toast.showRetry(errorMessage(e, 'ذخیرهٔ آواتار ناموفق بود.'), () => void chooseAvatar(avatar))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Box className="ta-personalization-page" sx={{ pb: '24px' }}>
      <Box
        component="header"
        sx={{
          height: 32,
          display: 'grid',
          gridTemplateColumns: '92px minmax(0, 1fr) 92px',
          alignItems: 'center',
          mb: '10px',
        }}
      >
        <Box
          component="button"
          type="button"
          onClick={() => nav('/app/profile')}
          sx={{
            justifySelf: 'start',
            p: 0,
            border: 0,
            bgcolor: 'transparent',
            color: tokens.primary2,
            fontFamily: 'inherit',
            fontSize: 12,
            display: 'flex',
            alignItems: 'center',
            gap: '4px',
            cursor: 'pointer',
            '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2, borderRadius: '6px' },
          }}
        >
          <AppIcon name="back" sx={{ '& svg': { width: 18, height: 18 } }} />
          بازگشت
        </Box>

        <Typography component="h1" sx={{ m: 0, textAlign: 'center', color: tokens.neutral7, fontSize: 14, fontWeight: 700, whiteSpace: 'nowrap' }}>
          شخصی‌سازی
        </Typography>

        <Box
          dir="ltr"
          aria-label={loading ? 'در حال دریافت امتیاز' : `${toFa(totalXp)} امتیاز`}
          sx={{
            justifySelf: 'end',
            minWidth: 76,
            height: 28,
            px: '6px',
            boxSizing: 'border-box',
            border: `1px solid ${tokens.primary2}`,
            borderRadius: '8px',
            color: tokens.primary2,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '5px',
            fontSize: 11,
          }}
        >
          {loading ? <CircularProgress size={14} color="inherit" /> : (
            <>
              <Box component="img" src={pandaCoin} alt="" sx={{ width: 18, height: 18 }} />
              <span>{toFa(totalXp)}</span>
            </>
          )}
        </Box>
      </Box>

      <Box
        role="tablist"
        aria-label="نوع شخصی‌سازی"
        sx={{
          height: 34,
          p: '3px',
          mb: '10px',
          display: 'grid',
          gridTemplateColumns: '1fr 1fr',
          gap: '3px',
          borderRadius: '7px',
          bgcolor: tokens.neutral3,
          boxSizing: 'border-box',
        }}
      >
        <Box
          role="tab"
          aria-selected="true"
          sx={{ display: 'grid', placeItems: 'center', borderRadius: '5px', bgcolor: tokens.primary2, color: tokens.accentOn, fontSize: 12, fontWeight: 500 }}
        >
          انتخاب پروفایل
        </Box>
        <Box
          role="tab"
          aria-selected="false"
          aria-disabled="true"
          sx={{ display: 'grid', placeItems: 'center', color: tokens.neutral6, fontSize: 12 }}
        >
          انتخاب کاور
        </Box>
      </Box>

      <Box sx={{ display: 'grid', direction: 'ltr', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px' }}>
        {DISPLAY_AVATARS.map((avatar) => {
          const selected = selectedId === avatar.id
          const available = avatar.price === 0 || totalXp >= avatar.price || selected

          return (
            <Box
              key={avatar.id}
              component="button"
              type="button"
              data-avatar-id={avatar.id}
              disabled={!available}
              onClick={() => void chooseAvatar(avatar)}
              aria-pressed={selected}
              aria-label={selected
                ? `${avatar.name}، انتخاب شده`
                : available
                  ? `${avatar.name}، انتخاب پروفایل`
                  : `${avatar.name}، نیازمند ${toFa(avatar.price)} امتیاز`}
              sx={{
                minWidth: 0,
                minHeight: 166,
                p: '12px 6px',
                border: `1px solid ${selected ? tokens.primary2 : tokens.border}`,
                borderRadius: '9px',
                bgcolor: tokens.surface,
                color: tokens.fg,
                fontFamily: 'inherit',
                direction: 'rtl',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                cursor: available ? 'pointer' : 'not-allowed',
                transition: 'border-color 160ms ease, transform 160ms ease',
                '&:hover': available ? { borderColor: tokens.primary2 } : undefined,
                '&:active': available ? { transform: 'scale(0.985)' } : undefined,
                '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2 },
                '&:disabled': { opacity: 0.58 },
                '@media (prefers-reduced-motion: reduce)': { transition: 'none' },
              }}
            >
              <Box component="img" src={avatar.image} alt="" sx={{ width: 78, height: 78, borderRadius: '50%', objectFit: 'cover', flex: 'none' }} />
              <Typography component="span" sx={{ mt: '7px', mb: '8px', minHeight: 20, fontSize: 11.5, lineHeight: 1.7 }}>
                {avatar.name}
              </Typography>

              <Box
                component="span"
                sx={{
                  width: 78,
                  minHeight: 28,
                  mt: 'auto',
                  border: selected ? 0 : `1px solid ${tokens.borderStrong}`,
                  borderRadius: '8px',
                  bgcolor: selected ? tokens.primary3 : 'transparent',
                  color: selected ? tokens.accentOn : tokens.neutral7,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: '5px',
                  boxSizing: 'border-box',
                  fontSize: 11,
                  fontWeight: selected ? 600 : 400,
                }}
              >
                {selected ? 'انتخاب شده' : avatar.price === 0 ? 'انتخاب' : (
                  <>
                    <PriceGlyph avatar={avatar} />
                    <span dir="ltr">{toFa(avatar.price)}</span>
                  </>
                )}
              </Box>
            </Box>
          )
        })}
      </Box>
    </Box>
  )
}
