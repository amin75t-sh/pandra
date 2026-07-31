import { Box, Drawer, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { SecondaryButton } from './Buttons'
import { toFa } from '../../utils/faDigits'
import type { Progress } from '../api/progressApi'

interface ProgressSheetProps {
  open: boolean
  onClose: () => void
  progress: Progress
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', py: '9px', borderBottom: `1px solid ${tokens.border}` }}>
      <Typography sx={{ fontSize: 13, color: tokens.muted }}>{label}</Typography>
      <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{value}</Typography>
    </Box>
  )
}

/**
 * Bottom sheet opened from the header chip — level, XP remaining, today's cap
 * usage, and streak, with a link to the full Progress profile (spec §4.1).
 */
export function ProgressSheet({ open, onClose, progress }: ProgressSheetProps) {
  const nav = useNavigate()
  const { currentLevel, totalXp, xpToNextLevel, dailyXpEarned, dailyXpCap, currentStreakDays } = progress
  const remaining = xpToNextLevel == null
    ? 'بیشینه'
    : `${toFa(xpToNextLevel)} امتیاز تا سطح بعد`

  return (
    <Drawer
      anchor="bottom"
      open={open}
      onClose={onClose}
      slotProps={{ paper: { sx: { maxWidth: 430, mx: 'auto', borderTopLeftRadius: '22px', borderTopRightRadius: '22px', p: '18px', bgcolor: tokens.bg } } }}
    >
      <Box aria-hidden="true" sx={{ width: 40, height: 4, borderRadius: '99px', bgcolor: tokens.border, mx: 'auto', mb: '14px' }} />
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '10px', mb: '10px' }}>
        <Box sx={{ width: 40, height: 40, borderRadius: '12px', display: 'grid', placeItems: 'center', bgcolor: tokens.amberSoft, color: tokens.amber, fontSize: 16, fontWeight: 800 }}>
          {toFa(currentLevel)}
        </Box>
        <Box>
          <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800 }}>سطح {toFa(currentLevel)}</Typography>
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>{remaining}</Typography>
        </Box>
      </Box>

      <Box sx={{ mt: '6px' }}>
        <Row label="امتیاز کل" value={`${toFa(totalXp)} امتیاز`} />
        <Row label="امروز" value={`${toFa(dailyXpEarned)} / ${toFa(dailyXpCap)}`} />
        <Row label="زنجیرهٔ فعالیت" value={`${toFa(currentStreakDays)} روز`} />
      </Box>

      <Box sx={{ mt: '16px' }}>
        <SecondaryButton onClick={() => { onClose(); nav('/app/progress') }}>
          مشاهدهٔ پیشرفت کامل
        </SecondaryButton>
      </Box>
    </Drawer>
  )
}
