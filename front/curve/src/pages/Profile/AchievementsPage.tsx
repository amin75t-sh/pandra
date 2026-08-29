import { useCallback } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { AppIcon } from '../../shared/icons/AppIcon'
import type { IconName } from '../../shared/icons/AppIcon'
import { ErrorState } from '../../shared/components/ErrorState'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { listAchievements } from '../../shared/api/accountApi'
import { toFa } from '../../utils/faDigits'
import { tokens } from '../../theme/tokens'

export function AchievementsPage() {
  const nav = useNavigate()
  useDocumentTitle('دستاوردها')
  const res = useAsync(useCallback(() => listAchievements(), []), {
    fallbackMessage: 'دریافت دستاوردها ناموفق بود.',
  })

  return (
    <Box className="ta-achievements-page">
      <BackHeader title="دستاوردها" onBack={() => nav('/app/profile')} />

      {res.error ? (
        <ErrorState message={res.error} onRetry={() => void res.reload()} />
      ) : res.data ? (
        <>
          <Typography sx={{ mb: '12px', color: tokens.muted, fontSize: 12 }}>
            {toFa(res.data.earnedCount)} از {toFa(res.data.totalCount)} دستاورد کسب شده
          </Typography>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '10px' }}>
            {res.data.achievements.map((achievement) => (
              <Card
                key={achievement.code}
                p="14px"
                sx={{ display: 'flex', alignItems: 'center', gap: '10px', opacity: achievement.earned ? 1 : 0.5 }}
              >
                <Box
                  sx={{
                    flex: 'none',
                    width: 40,
                    height: 40,
                    display: 'grid',
                    placeItems: 'center',
                    borderRadius: '10px',
                    bgcolor: achievement.earned ? tokens.aquaPale : tokens.neutral3,
                  }}
                >
                  <AppIcon
                    name={achievement.icon as IconName}
                    sx={{ color: achievement.earned ? tokens.tealDark : tokens.neutral6, '& svg': { width: 22, height: 22 } }}
                  />
                </Box>
                <Box sx={{ minWidth: 0 }}>
                  <Typography sx={{ fontSize: 12.5, fontWeight: 700, color: tokens.fg }}>{achievement.label}</Typography>
                  <Typography sx={{ fontSize: 10.5, color: tokens.faint }}>
                    {achievement.earned ? 'کسب شده' : 'قفل'}
                  </Typography>
                </Box>
              </Card>
            ))}
          </Box>
        </>
      ) : (
        <Box sx={{ display: 'grid', placeItems: 'center', p: 4 }}><CircularProgress size={24} /></Box>
      )}
    </Box>
  )
}
