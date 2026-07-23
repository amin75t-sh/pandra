import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { ProgressRing } from '../../../shared/components/ProgressRing'
import { Chip } from '../../../shared/components/Chip'
import { toFa } from '../../../utils/faDigits'
import { xp } from '../../../utils/format'
import { dayGoal } from '../../../shared/data/mockData'

/**
 * Home daily-goal card — ring (percent of daily minutes) on the inline-start,
 * goal copy + status chips on the inline-end. Mirrors `.day-goal`.
 */
export function DayGoalRing() {
  const pct = Math.round((dayGoal.minutesDone / dayGoal.minutesTarget) * 100)
  return (
    <Card className="ta-day-goal" p="14px" sx={{ display: 'grid', gridTemplateColumns: '84px 1fr', gap: '14px', alignItems: 'center', mb: '14px', borderRadius: '18px' }}>
      <ProgressRing value={pct} size={84} stroke={8}>
        <Box>
          <Typography component="strong" sx={{ display: 'block', fontSize: 17, fontWeight: 800 }}>
            {toFa(dayGoal.minutesDone)}
          </Typography>
          <Typography component="span" sx={{ fontSize: 8, color: tokens.muted }}>
            از {toFa(dayGoal.minutesTarget)} دقیقه
          </Typography>
        </Box>
      </ProgressRing>

      <Box>
        <Typography component="h2" sx={{ m: 0, mb: '2px', fontSize: 15, fontWeight: 800 }}>
          {dayGoal.title}
        </Typography>
        <Typography sx={{ m: 0, mb: 1, color: tokens.muted, fontSize: 11 }}>
          {dayGoal.subtitle}
        </Typography>
        <Box sx={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
          <Chip icon="bolt" variant="xp">{xp(dayGoal.xp)}</Chip>
          <Chip icon="flame" variant="live">{toFa(dayGoal.streak)} روز</Chip>
          <Chip icon="medal" variant="reward">سطح {toFa(dayGoal.level)}</Chip>
        </Box>
      </Box>
    </Card>
  )
}
