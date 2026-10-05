import { useEffect, useState } from 'react'
import { Typography } from '@mui/material'
import { formatClock, remainingSeconds } from '../../../shared/api/finalExamMappers'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'

/** Display-only countdown. The answers are on paper, so running out locks nothing. */
export function ExamTimer({ startedAt, durationMinutes }: { startedAt: string; durationMinutes: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [])
  const left = remainingSeconds(startedAt, durationMinutes, now)
  return (
    <Typography role="timer" aria-live="off"
      sx={{ fontSize: 15, fontWeight: 700, color: left === 0 ? tokens.error : tokens.fg, fontVariantNumeric: 'tabular-nums' }}>
      {left === 0 ? 'وقت تمام شد' : toFa(formatClock(left))}
    </Typography>
  )
}
