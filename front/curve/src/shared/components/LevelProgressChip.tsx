import { useState } from 'react'
import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { useUserProgress } from '../context/ProgressProvider'
import { ProgressSheet } from './ProgressSheet'

/**
 * Compact always-available header element: `سطح ۴  [▓▓▓░░]  ۶۰/۲۵۰` (spec §4.1).
 * Bar/text show progress WITHIN the current level; tapping opens the progress
 * sheet. Renders nothing until progress is available (i.e. for signed-in users).
 */
export function LevelProgressChip() {
  const { progress } = useUserProgress()
  const [open, setOpen] = useState(false)

  if (!progress) return null
  const { currentLevel, totalXp, levelMinXp, nextLevelMinXp } = progress
  const span = nextLevelMinXp != null ? nextLevelMinXp - levelMinXp : 0
  const into = Math.max(0, totalXp - levelMinXp)
  const pct = nextLevelMinXp != null && span > 0 ? Math.min(100, Math.round((into / span) * 100)) : 100
  const label = nextLevelMinXp != null ? `${toFa(into)}/${toFa(span)}` : 'بیشینه'

  return (
    <>
      <Box
        component="button"
        type="button"
        onClick={() => setOpen(true)}
        aria-label={`سطح ${toFa(currentLevel)}، مشاهدهٔ پیشرفت`}
        sx={{
          display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer',
          border: `1px solid ${tokens.amberBorder}`, borderRadius: '99px',
          bgcolor: tokens.amberPale, px: '10px', py: '5px', color: tokens.fg,
        }}
      >
        <Typography component="span" sx={{ fontSize: 12, fontWeight: 800, whiteSpace: 'nowrap' }}>
          سطح {toFa(currentLevel)}
        </Typography>
        <Box aria-hidden="true" sx={{ width: 52, height: 6, borderRadius: '99px', bgcolor: tokens.amberSoft, overflow: 'hidden' }}>
          <Box sx={{ width: `${pct}%`, height: '100%', bgcolor: tokens.amber, transition: 'width .3s ease' }} />
        </Box>
        <Typography component="span" dir="ltr" sx={{ fontSize: 11, fontWeight: 700, color: tokens.muted, whiteSpace: 'nowrap' }}>
          {label}
        </Typography>
      </Box>
      <ProgressSheet open={open} onClose={() => setOpen(false)} progress={progress} />
    </>
  )
}
