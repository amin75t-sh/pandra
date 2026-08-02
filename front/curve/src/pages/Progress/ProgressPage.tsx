import { useCallback, useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { ErrorState } from '../../shared/components/ErrorState'
import { toFa } from '../../utils/faDigits'
import { useUserProgress } from '../../shared/context/ProgressProvider'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { listXpEvents } from '../../shared/api/progressApi'
import type { XpEventItem } from '../../shared/api/progressApi'
import { errorMessage } from '../../shared/api/client'

const EVENT_LABEL: Record<string, string> = {
  exercise_correct_easy: 'پاسخ درست (آسان)',
  exercise_correct_medium: 'پاسخ درست (متوسط)',
  exercise_correct_hard: 'پاسخ درست (دشوار)',
  mistake_corrected: 'اصلاح اشتباه',
  lesson_completed: 'تکمیل درس',
  daily_challenge_completed: 'چالش روزانه',
  daily_streak_bonus: 'پاداش زنجیره',
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <Box sx={{ flex: 1, textAlign: 'center' }}>
      <Typography sx={{ fontSize: 20, fontWeight: 800, color: tokens.tealDark }}>{value}</Typography>
      <Typography sx={{ fontSize: 11, color: tokens.muted, mt: '2px' }}>{label}</Typography>
    </Box>
  )
}

/** Full progression profile: level, XP, streak, daily cap, recent XP events. */
export function ProgressPage() {
  const nav = useNavigate()
  const { progress, refresh } = useUserProgress()
  const [events, setEvents] = useState<XpEventItem[]>([])
  const [eventsError, setEventsError] = useState<string | null>(null)

  useDocumentTitle('پیشرفت من')

  const loadEvents = useCallback(() => {
    setEventsError(null)
    listXpEvents(20)
      .then((r) => setEvents(r.events))
      .catch((e: unknown) => setEventsError(errorMessage(e, 'بارگذاری فعالیت‌ها ناموفق بود.')))
  }, [])

  useEffect(() => {
    void refresh()
    loadEvents()
  }, [refresh, loadEvents])

  if (!progress) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="پیشرفت من" onBack={() => nav('/app/profile')} />
        <Typography sx={{ textAlign: 'center', mt: '40px', color: tokens.muted, fontSize: 13 }}>
          برای دیدن پیشرفت، وارد شو و کمی یادگیری را شروع کن.
        </Typography>
      </Box>
    )
  }

  const { currentLevel, totalXp, xpToNextLevel, levelMinXp, nextLevelMinXp,
    currentStreakDays, longestStreakDays, dailyXpEarned, dailyXpCap } = progress
  const span = nextLevelMinXp != null ? nextLevelMinXp - levelMinXp : 0
  const into = Math.max(0, totalXp - levelMinXp)
  const pct = nextLevelMinXp != null && span > 0 ? Math.min(100, Math.round((into / span) * 100)) : 100

  return (
    <Box className="ta-stagger">
      <BackHeader title="پیشرفت من" onBack={() => nav('/app/profile')} />

      {/* Level + progress bar */}
      <Card p="16px" sx={{ mb: '12px' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '12px' }}>
          <Typography component="h1" sx={{ m: 0, fontSize: 18, fontWeight: 800 }}>سطح {toFa(currentLevel)}</Typography>
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>
            {xpToNextLevel == null ? 'بیشینه' : `${toFa(xpToNextLevel)} امتیاز تا سطح بعد`}
          </Typography>
        </Box>
        <Box sx={{ height: 10, borderRadius: '99px', bgcolor: tokens.amberSoft, overflow: 'hidden' }}>
          <Box sx={{ width: `${pct}%`, height: '100%', bgcolor: tokens.amber, transition: 'width .3s ease' }} />
        </Box>
        <Typography dir="ltr" sx={{ textAlign: 'end', mt: '6px', fontSize: 11, color: tokens.muted }}>
          {toFa(totalXp)} امتیاز
        </Typography>
      </Card>

      {/* Stats */}
      <Card p="16px" sx={{ mb: '12px', display: 'flex', gap: '8px' }}>
        <Stat label="زنجیرهٔ فعلی" value={`${toFa(currentStreakDays)} روز`} />
        <Stat label="بلندترین زنجیره" value={`${toFa(longestStreakDays)} روز`} />
        <Stat label="امروز" value={`${toFa(dailyXpEarned)}/${toFa(dailyXpCap)}`} />
      </Card>

      {/* Recent events */}
      <Typography component="h2" sx={{ m: '4px 0 8px', fontSize: 13, fontWeight: 800, color: tokens.navySoft }}>
        فعالیت‌های اخیر
      </Typography>
      {eventsError ? (
        <ErrorState message={eventsError} onRetry={loadEvents} />
      ) : events.length === 0 ? (
        <Typography sx={{ fontSize: 12, color: tokens.muted, textAlign: 'center', mt: '16px' }}>
          هنوز فعالیتی ثبت نشده است.
        </Typography>
      ) : (
        <Box sx={{ display: 'grid', gap: '8px' }}>
          {events.map((e) => (
            <Card key={e.eventId} p="12px 14px" sx={{ mb: 0, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <Typography sx={{ fontSize: 13, fontWeight: 700 }}>
                {EVENT_LABEL[e.eventType] ?? e.eventType}
              </Typography>
              <Typography dir="ltr" sx={{ fontSize: 13, fontWeight: 800, color: e.awardedXp > 0 ? tokens.amber : tokens.muted }}>
                +{toFa(e.awardedXp)}
              </Typography>
            </Card>
          ))}
        </Box>
      )}
    </Box>
  )
}
