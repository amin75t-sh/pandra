import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { AppHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { ProgressRing } from '../../shared/components/ProgressRing'
import { ProgressTrack } from '../../shared/components/ProgressTrack'
import { SectionTitle } from '../../shared/components/SectionTitle'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useToast } from '../../shared/components/Toast'
import { xp } from '../../utils/format'
import { toFa } from '../../utils/faDigits'
import { profile } from '../../shared/data/mockData'
import type { IconName } from '../../shared/icons/AppIcon'

/** Profile — identity card, stats, badges, activity, settings. */
export function ProfilePage() {
  const toast = useToast()

  return (
    <Box className="ta-stagger">
      <AppHeader
        title="پروفایل"
        compact
        actionIcon="settings"
        actionLabel="تنظیمات"
        onAction={() => toast.show('تنظیمات حساب')}
      />

      {/* Identity hero */}
      <Card className="ta-profile-hero" p="20px 14px" sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '10px', mb: '14px', borderRadius: '18px' }}>
        <Box sx={{ position: 'relative', width: 76, height: 76 }}>
          <ProgressRing value={profile.xpProgress} size={76} stroke={4}>
            <Box
              sx={{
                position: 'absolute',
                inset: '7px',
                borderRadius: '50%',
                display: 'grid',
                placeItems: 'center',
                backgroundColor: tokens.aquaSoft,
                color: '#0b5f59',
                fontSize: 22,
                fontWeight: 800,
              }}
            >
              {profile.initial}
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
            سطح {toFa(profile.level)}
          </Box>
        </Box>
        <Typography component="h2" sx={{ m: '6px 0 0', fontSize: 18, fontWeight: 800 }}>
          {profile.name}
        </Typography>
        <Typography sx={{ m: '1px 0 0', color: tokens.muted, fontSize: 11 }}>{profile.sub}</Typography>

        <Box sx={{ width: '100%', mt: '6px' }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, mb: '5px' }}>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 10 }}>
              تا سطح {toFa(profile.level + 1)}
            </Typography>
            <Typography component="strong" dir="ltr" sx={{ fontSize: 10 }}>
              {`${toFa(profile.xp)} / ${toFa(profile.xpToNext)} XP`}
            </Typography>
          </Box>
          <ProgressTrack value={profile.xpProgress} />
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
            <AppIcon name={s.icon as IconName} sx={{ display: 'flex', justifyContent: 'center', mb: '5px', color: '#0b5f59', '& svg': { width: 17, height: 17 } }} />
            <Typography component="strong" sx={{ display: 'block', fontSize: 15, fontWeight: 800 }}>
              {s.value}
            </Typography>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 9 }}>
              {s.label}
            </Typography>
          </Box>
        ))}
      </Box>

      {/* Badges */}
      <Box sx={{ mb: '18px' }}>
        <SectionTitle title="دستاوردها" meta={`${toFa(3)} از ${toFa(8)}`} />
        <Box
          className="ta-badge-row"
          sx={{ display: 'flex', gap: '8px', overflowX: 'auto', scrollbarWidth: 'none', pb: '2px', '&::-webkit-scrollbar': { display: 'none' } }}
        >
          {profile.badges.map((b) => (
            <Box
              key={b.label}
              className="ta-badge"
              sx={{
                flex: 'none',
                width: 76,
                p: '11px 6px',
                border: `1px solid ${tokens.border}`,
                borderRadius: '12px',
                backgroundColor: '#ffffff',
                textAlign: 'center',
                opacity: b.locked ? 0.42 : 1,
              }}
            >
              <Box
                sx={{
                  width: 34,
                  height: 34,
                  m: '0 auto 6px',
                  display: 'grid',
                  placeItems: 'center',
                  borderRadius: '50%',
                  backgroundColor: b.locked ? tokens.border : tokens.aquaSoft,
                  color: b.locked ? tokens.muted : '#0b5f59',
                }}
              >
                <AppIcon name={b.icon as IconName} sx={{ '& svg': { width: 16, height: 16 } }} />
              </Box>
              <Typography component="small" sx={{ display: 'block', fontSize: 9, fontWeight: 600, lineHeight: 1.3 }}>
                {b.label}
              </Typography>
            </Box>
          ))}
        </Box>
      </Box>

      {/* Recent activity */}
      <Box sx={{ mb: '18px' }}>
        <SectionTitle title="کارهای اخیر" meta="امروز" />
        <Card className="ta-activity-list" p="2px 14px" surface="#ffffff" sx={{ borderRadius: '18px' }}>
          {profile.activities.map((a, i) => (
            <Box
              key={a.title}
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
                sx={{ width: 36, height: 36, borderRadius: '12px', display: 'grid', placeItems: 'center', color: '#0b5f59', backgroundColor: tokens.aquaPale }}
              >
                <AppIcon name={a.icon as IconName} sx={{ '& svg': { width: 18, height: 18 } }} />
              </Box>
              <Box>
                <Typography component="strong" sx={{ display: 'block', fontSize: 12 }}>
                  {a.title}
                </Typography>
                <Typography component="span" sx={{ color: tokens.muted, fontSize: 9 }}>
                  {a.time}
                </Typography>
              </Box>
              <Typography dir="ltr" sx={{ color: '#16a34a', fontSize: 11, fontWeight: 800 }}>{a.xp}</Typography>
            </Box>
          ))}
        </Card>
      </Box>

      {/* Settings */}
      <Box sx={{ mb: 1 }}>
        <SectionTitle title="تنظیمات" />
        <Card className="ta-settings-list" p={0} surface="#ffffff" sx={{ overflow: 'hidden', borderRadius: '18px' }}>
          {profile.settings.map((row, i) => (
            <Box
              key={row.label}
              component="button"
              type="button"
              onClick={() => toast.show(row.label)}
              className="ta-settings-row"
              sx={{
                display: 'grid',
                gridTemplateColumns: '18px 1fr auto auto',
                gap: '10px',
                alignItems: 'center',
                width: '100%',
                p: '13px 14px',
                backgroundColor: 'transparent',
                border: 0,
                borderBottom: i < profile.settings.length - 1 ? `1px solid ${tokens.border}` : 'none',
                cursor: 'pointer',
                textAlign: 'start',
                fontSize: 13,
                fontWeight: 600,
                color: 'inherit',
                '&:active': { backgroundColor: tokens.aquaPale },
              }}
            >
              <AppIcon name={row.icon as IconName} sx={{ color: '#0b5f59', '& svg': { width: 18, height: 18 } }} />
              <Box component="span">{row.label}</Box>
              {row.value && (
                <Box component="span" sx={{ color: tokens.muted, fontSize: 11, fontWeight: 500 }}>
                  {row.value}
                </Box>
              )}
              <AppIcon name="chevron" sx={{ color: tokens.muted, '& svg': { width: 15, height: 15 } }} />
            </Box>
          ))}
        </Card>
      </Box>

      {/* quiet reference to xp formatter so it isn't unused if data changes */}
      <Box sx={{ display: 'none' }}>{xp(profile.xp)}</Box>
    </Box>
  )
}
