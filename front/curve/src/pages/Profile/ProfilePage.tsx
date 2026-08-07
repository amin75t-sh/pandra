import { useCallback } from 'react'
import { Box, Typography, CircularProgress } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { ProgressRing } from '../../shared/components/ProgressRing'
import { ProgressTrack } from '../../shared/components/ProgressTrack'
import { SectionTitle } from '../../shared/components/SectionTitle'
import { AchievementCarousel } from '../../shared/components/AchievementCarousel'
import { ErrorState, EmptyState } from '../../shared/components/ErrorState'
import { AppIcon } from '../../shared/icons/AppIcon'
import type { IconName } from '../../shared/icons/AppIcon'
import { SettingsList } from './components/SettingsList'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useAuth } from '../../shared/hooks/useAuth'
import { getProfile, getSettings } from '../../shared/api/accountApi'
import type { AppSettings } from '../../shared/api/accountApi'
import { toFa } from '../../utils/faDigits'
import { relativeFa } from '../../utils/faDate'

/** First letter of the display name, for the avatar disc. */
const initialOf = (name: string | null): string => (name?.trim()?.[0] ?? '؟')

/** Grade + field as one line, skipping whichever the account hasn't set. */
function subtitleOf(grade: string | null, field: string | null): string {
  const parts = [grade, field].filter(Boolean)
  return parts.length ? parts.join(' — ') : 'اطلاعات تحصیلی ثبت نشده'
}

/** Profile — identity card, stats, achievements, activity, settings. */
export function ProfilePage() {
  const nav = useNavigate()
  const { logout } = useAuth()
  useDocumentTitle('پروفایل')

  const profileRes = useAsync(useCallback(() => getProfile(), []), {
    fallbackMessage: 'دریافت پروفایل ناموفق بود.',
  })
  const settingsRes = useAsync(useCallback(() => getSettings(), []), {
    fallbackMessage: 'دریافت تنظیمات ناموفق بود.',
  })

  const profile = profileRes.data

  if (profileRes.loading && !profile) {
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', minHeight: '50dvh' }}>
        <CircularProgress size={28} />
      </Box>
    )
  }

  if (profileRes.error || !profile) {
    return (
      <Box>
        <AppHeader title="پروفایل" compact />
        <ErrorState
          message={profileRes.error ?? 'پروفایل در دسترس نیست.'}
          onRetry={() => void profileRes.reload()}
        />
      </Box>
    )
  }

  // Share of the way to the next level. At max level there is no next
  // threshold, so the ring reads as complete rather than dividing by zero.
  const levelSpan = (profile.nextLevelMinXp ?? profile.totalXp) - profile.levelMinXp
  const xpProgress = levelSpan > 0
    ? Math.round(((profile.totalXp - profile.levelMinXp) / levelSpan) * 100)
    : 100

  return (
    <Box className="ta-stagger">
      <AppHeader title="پروفایل" compact />

      {/* Identity hero */}
      <Card className="ta-profile-hero" p="20px 14px" sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '10px', mb: '14px', borderRadius: '18px' }}>
        <Box sx={{ position: 'relative', width: 76, height: 76 }}>
          <ProgressRing value={xpProgress} size={76} stroke={4}>
            <Box
              sx={{
                position: 'absolute',
                inset: '7px',
                borderRadius: '50%',
                display: 'grid',
                placeItems: 'center',
                backgroundColor: tokens.aquaSoft,
                color: tokens.tealDark,
                fontSize: 22,
                fontWeight: 800,
              }}
            >
              {initialOf(profile.displayName)}
            </Box>
          </ProgressRing>
          <Box
            className="ta-level-tag"
            sx={{
              position: 'absolute',
              bottom: '-4px',
              insetInlineStart: '50%',
              transform: 'translateX(-50%)',
              px: '9px',
              py: '2px',
              borderRadius: '99px',
              backgroundColor: tokens.fg,
              color: '#ffffff',
              fontSize: 9,
              fontWeight: 700,
              whiteSpace: 'nowrap',
            }}
          >
            سطح {toFa(profile.currentLevel)}
          </Box>
        </Box>
        <Typography component="h2" sx={{ m: '6px 0 0', fontSize: 18, fontWeight: 800 }}>
          {profile.displayName ?? 'دانش‌آموز'}
        </Typography>
        <Typography sx={{ m: '1px 0 0', color: tokens.muted, fontSize: 11 }}>
          {subtitleOf(profile.grade, profile.field)}
        </Typography>

        <Box sx={{ width: '100%', mt: '6px' }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, mb: '5px' }}>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 10 }}>
              {profile.nextLevelMinXp === null
                ? 'بالاترین سطح'
                : `تا سطح ${toFa(profile.currentLevel + 1)}`}
            </Typography>
            <Typography component="strong" dir="ltr" sx={{ fontSize: 10 }}>
              {profile.nextLevelMinXp === null
                ? `${toFa(profile.totalXp)} XP`
                : `${toFa(profile.totalXp)} / ${toFa(profile.nextLevelMinXp)} XP`}
            </Typography>
          </Box>
          <ProgressTrack value={xpProgress} />
        </Box>
      </Card>

      {/* Stats */}
      <Box className="ta-stat-grid" sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px', mb: '18px' }}>
        {profile.stats.map((s) => (
          <Box
            key={s.label}
            className="ta-stat-cell"
            sx={{ p: '12px 6px', border: `1px solid ${tokens.border}`, borderRadius: '12px', backgroundColor: '#ffffff', textAlign: 'center' }}
          >
            <AppIcon name={s.icon as IconName} sx={{ display: 'flex', justifyContent: 'center', mb: '5px', color: tokens.tealDark, '& svg': { width: 17, height: 17 } }} />
            <Typography component="strong" sx={{ display: 'block', fontSize: 15, fontWeight: 800 }}>
              {toFa(s.value)}
            </Typography>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 9 }}>
              {s.label}
            </Typography>
          </Box>
        ))}
      </Box>

      {/* Achievements */}
      <Box sx={{ mb: '18px' }}>
        <SectionTitle
          title="دستاوردها"
          meta={`${toFa(profile.earnedAchievementCount)} از ${toFa(profile.totalAchievementCount)}`}
        />
        <AchievementCarousel achievements={profile.achievements} />
      </Box>

      {/* Recent activity */}
      <Box sx={{ mb: '18px' }}>
        <SectionTitle title="کارهای اخیر" />
        <Card className="ta-activity-list" p="2px 14px" surface="#ffffff" sx={{ borderRadius: '18px' }}>
          {profile.activities.length === 0 ? (
            <EmptyState
              title="هنوز فعالیتی ثبت نشده"
              hint="یک درس بخوان یا جلسهٔ تمرکز بگیر تا اینجا ظاهر شود."
            />
          ) : (
            profile.activities.map((a, i) => (
              <Box
                key={`${a.title}-${a.createdAt}`}
                className="ta-activity-row"
                sx={{
                  display: 'grid',
                  gridTemplateColumns: '38px 1fr auto',
                  alignItems: 'center',
                  gap: '9px',
                  minHeight: 61,
                  borderBottom: i < profile.activities.length - 1 ? `1px solid ${tokens.border}` : 'none',
                }}
              >
                <Box
                  className="ta-activity-icon"
                  sx={{ width: 36, height: 36, borderRadius: '12px', display: 'grid', placeItems: 'center', color: tokens.tealDark, backgroundColor: tokens.aquaPale }}
                >
                  <AppIcon name={a.icon as IconName} sx={{ '& svg': { width: 18, height: 18 } }} />
                </Box>
                <Box>
                  <Typography component="strong" sx={{ display: 'block', fontSize: 12 }}>
                    {a.title}
                  </Typography>
                  <Typography component="span" sx={{ color: tokens.muted, fontSize: 9 }}>
                    {relativeFa(a.createdAt)}
                  </Typography>
                </Box>
                <Typography dir="ltr" sx={{ color: tokens.success1, fontSize: 11, fontWeight: 800 }}>
                  {`+${toFa(a.xp)} XP`}
                </Typography>
              </Box>
            ))
          )}
        </Card>
      </Box>

      {/* Settings */}
      <Box sx={{ mb: 1 }}>
        <SectionTitle title="تنظیمات" />
        {settingsRes.error ? (
          <ErrorState message={settingsRes.error} onRetry={() => void settingsRes.reload()} />
        ) : settingsRes.data ? (
          <SettingsList
            settings={settingsRes.data}
            onChange={(next: AppSettings) => settingsRes.setData(next)}
          />
        ) : (
          <Box sx={{ display: 'grid', placeItems: 'center', p: 3 }}>
            <CircularProgress size={22} />
          </Box>
        )}
      </Box>

      <Box
        component="button"
        type="button"
        onClick={() => {
          logout()
          nav('/phone', { replace: true })
        }}
        sx={{
          display: 'block',
          width: '100%',
          mt: '4px',
          p: '13px',
          border: 0,
          background: 'transparent',
          color: tokens.error1,
          fontFamily: 'inherit',
          fontSize: 13,
          fontWeight: 700,
          cursor: 'pointer',
          '&:focus-visible': { outline: `2px solid ${tokens.error1}`, outlineOffset: 2, borderRadius: '8px' },
        }}
      >
        خروج از حساب
      </Box>
    </Box>
  )
}
