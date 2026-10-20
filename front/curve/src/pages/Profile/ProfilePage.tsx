import { useCallback } from 'react'
import { Box, Typography } from '@mui/material'
import { ProfileSkeleton } from '../../shared/components/Skeletons'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { APP_INLINE_GUTTER } from '../../theme/layout'
import { ErrorState } from '../../shared/components/ErrorState'
import { AppIcon } from '../../shared/icons/AppIcon'
import type { IconName } from '../../shared/icons/AppIcon'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { getProfile } from '../../shared/api/accountApi'
import type { Achievement } from '../../shared/api/accountApi'
import { toFa } from '../../utils/faDigits'
import { avatarByIdOrDefault } from './personalizationCatalog'
import { PlanCard } from './components/PlanCard'
import { InviteCard } from './components/InviteCard'

const LEVEL_SEGMENTS = 12
const ACHIEVEMENT_PREVIEW_COUNT = 4

/** Earned badges first, so the 4-slot preview favors what the learner actually has. */
function previewAchievements(achievements: Achievement[]): Achievement[] {
  return [...achievements]
    .sort((a, b) => Number(b.earned) - Number(a.earned))
    .slice(0, ACHIEVEMENT_PREVIEW_COUNT)
}

function subtitleOf(grade: string | null, field: string | null): string {
  const parts = [grade, field].filter(Boolean)
  return parts.length ? parts.join(' ') : 'اطلاعات تحصیلی ثبت نشده'
}

function EditGlyph() {
  return (
    <Box component="svg" viewBox="0 0 24 24" aria-hidden="true" sx={{ width: 14, height: 14 }}>
      <path d="M5 19h4l10-10-4-4L5 15v4Z" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
      <path d="m13.5 6.5 4 4M12 19h7" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </Box>
  )
}

export function ProfilePage() {
  const nav = useNavigate()
  useDocumentTitle('پروفایل')
  const profileRes = useAsync(useCallback(() => getProfile(), []), {
    fallbackMessage: 'دریافت پروفایل ناموفق بود.',
  })
  const profile = profileRes.data

  if (profileRes.loading && !profile) {
    return <Box aria-busy="true" sx={{ mx: `calc(-1 * ${APP_INLINE_GUTTER})`, mt: '-20px' }}><ProfileSkeleton /></Box>
  }

  if (profileRes.error || !profile) {
    return <ErrorState message={profileRes.error ?? 'پروفایل در دسترس نیست.'} onRetry={() => void profileRes.reload()} />
  }

  const levelSpan = profile.nextLevelMinXp === null
    ? 0
    : profile.nextLevelMinXp - profile.levelMinXp
  const xpProgress = levelSpan > 0
    ? Math.max(0, Math.min(100, Math.round(((profile.totalXp - profile.levelMinXp) / levelSpan) * 100)))
    : profile.totalXp > 0
      ? 100
      : 0
  const filledSegments = Math.round((xpProgress / 100) * LEVEL_SEGMENTS)
  const focusHours = profile.stats.find((item) => item.label === 'ساعت تمرکز')?.value ?? '۰'
  const chosenAvatar = avatarByIdOrDefault(profile.avatarId)
  const achievementPreview = previewAchievements(profile.achievements)
  const statCells = [
    { value: profile.totalXp, label: 'امتیاز' },
    { value: profile.currentStreakDays, label: 'روز زنجیره' },
    { value: focusHours, label: 'ساعت تمرکز' },
    { value: '—', label: 'رتبه' },
  ]

  return (
    <Box className="ta-profile-page" sx={{ mx: `calc(-1 * ${APP_INLINE_GUTTER})`, mt: '-20px', pb: '24px' }}>
      {/* Decorative brand band behind the avatar. */}
      <Box
        aria-hidden
        sx={{
          height: 100,
          background: `linear-gradient(135deg, ${tokens.primary2}, ${tokens.teal})`,
        }}
      />

      <Box sx={{ px: APP_INLINE_GUTTER }}>
        <Box sx={{ position: 'relative', width: 80, height: 80, mx: 'auto', mt: '-41px' }}>
          <Box
            component="button"
            type="button"
            aria-label="شخصی‌سازی آواتار پروفایل"
            onClick={() => nav('/app/profile/personalize')}
            sx={{
              width: 80,
              height: 80,
              p: 0,
              display: 'grid',
              placeItems: 'center',
              borderRadius: '50%',
              border: `3px solid ${tokens.neutral2}`,
              bgcolor: tokens.neutral7,
              overflow: 'hidden',
              cursor: 'pointer',
              '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2 },
            }}
          >
            <Box component="img" src={chosenAvatar.image} alt="" sx={{ width: '100%', height: '100%', objectFit: 'cover' }} />
          </Box>
          <Box
            aria-hidden="true"
            sx={{
              position: 'absolute',
              insetInlineStart: -4,
              bottom: -1,
              width: 24,
              height: 24,
              display: 'grid',
              placeItems: 'center',
              borderRadius: '5px',
              border: `1px solid ${tokens.borderStrong}`,
              bgcolor: tokens.surface,
              color: tokens.neutral7,
              boxShadow: '0 1px 4px rgba(0,0,0,0.08)',
              pointerEvents: 'none',
            }}
          >
            <EditGlyph />
          </Box>
        </Box>

        <Typography component="h1" sx={{ m: '8px 0 0', textAlign: 'center', color: tokens.fg, fontSize: 18, lineHeight: 1.7, fontWeight: 700 }}>
          {profile.displayName ?? 'دانش‌آموز'}
        </Typography>
        <Typography sx={{ mt: '1px', textAlign: 'center', color: tokens.neutral7, fontSize: 11.5, lineHeight: 1.7 }}>
          {subtitleOf(profile.grade, profile.field)}
        </Typography>

        <Box sx={{ mt: '10px', display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '8px' }}>
          {statCells.map((stat) => (
            <Box
              key={stat.label}
              sx={{
                minHeight: 58,
                display: 'grid',
                placeItems: 'center',
                alignContent: 'center',
                borderRadius: '8px',
                bgcolor: tokens.neutral3,
                textAlign: 'center',
              }}
            >
              <Typography component="strong" sx={{ display: 'block', color: tokens.primary2, fontSize: 14, lineHeight: 1.6, fontWeight: 700 }}>
                {toFa(stat.value)}
              </Typography>
              <Typography component="span" sx={{ display: 'block', color: tokens.neutral7, fontSize: 10.5, lineHeight: 1.6 }}>
                {stat.label}
              </Typography>
            </Box>
          ))}
        </Box>

        <PlanCard />
        <InviteCard />

        <Box
          component="button"
          type="button"
          onClick={() => nav('/app/profile/settings')}
          sx={{
            width: '100%',
            height: 36,
            mt: '8px',
            border: `1px solid ${tokens.primary2}`,
            borderRadius: '20px',
            bgcolor: 'transparent',
            color: tokens.primary2,
            fontFamily: 'inherit',
            fontSize: 11.5,
            cursor: 'pointer',
            '&:hover': { bgcolor: tokens.accentPale },
            '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2 },
          }}
        >
          تنظیمات
        </Box>

        <Box sx={{ height: 73, boxSizing: 'border-box', mt: '20px', p: '12px', border: `1px solid ${tokens.border}`, borderRadius: '8px', bgcolor: tokens.surface }}>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '12px' }}>
            <Typography sx={{ color: tokens.neutral7, fontSize: 11.5 }}>
              {profile.nextLevelMinXp === null ? 'بالاترین سطح' : `فاصله تا سطح ${toFa(profile.currentLevel + 1)}`}
            </Typography>
            <Typography sx={{ color: tokens.primary2, fontSize: 11, fontWeight: 600 }}>
              {toFa(filledSegments)} از {toFa(LEVEL_SEGMENTS)}
            </Typography>
          </Box>
          <Box
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={xpProgress}
            aria-label="پیشرفت سطح"
            sx={{ display: 'grid', gridTemplateColumns: `repeat(${LEVEL_SEGMENTS}, 1fr)`, gap: '4px' }}
          >
            {Array.from({ length: LEVEL_SEGMENTS }, (_, index) => (
              <Box
                key={index}
                sx={{ height: 7, borderRadius: '5px', bgcolor: index < filledSegments ? tokens.primary3 : tokens.neutral3 }}
              />
            ))}
          </Box>
        </Box>

        <Box sx={{ minHeight: 137, boxSizing: 'border-box', mt: '20px', p: '12px', border: `1px solid ${tokens.border}`, borderRadius: '8px', bgcolor: tokens.surface }}>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '20px' }}>
            <Typography sx={{ color: tokens.neutral7, fontSize: 11.5 }}>
              دستاوردها ({toFa(profile.earnedAchievementCount)}/{toFa(profile.totalAchievementCount)})
            </Typography>
            <Box
              component="button"
              type="button"
              onClick={() => nav('/app/profile/achievements')}
              sx={{ p: 0, border: 0, bgcolor: 'transparent', color: tokens.primary2, fontSize: 10.5, fontWeight: 600, fontFamily: 'inherit', cursor: 'pointer' }}
            >
              مشاهده همه
            </Box>
          </Box>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '7px' }}>
            {achievementPreview.map((achievement) => (
              <Box
                key={achievement.code}
                role="img"
                aria-label={achievement.earned ? achievement.label : `${achievement.label} — قفل`}
                sx={{
                  aspectRatio: '1',
                  display: 'grid',
                  placeItems: 'center',
                  borderRadius: '7px',
                  bgcolor: achievement.earned ? tokens.aquaPale : tokens.neutral3,
                  opacity: achievement.earned ? 1 : 0.45,
                }}
              >
                <AppIcon
                  name={achievement.icon as IconName}
                  sx={{ color: achievement.earned ? tokens.accent : tokens.neutral6, '& svg': { width: 26, height: 26 } }}
                />
              </Box>
            ))}
          </Box>
        </Box>
      </Box>
    </Box>
  )
}
