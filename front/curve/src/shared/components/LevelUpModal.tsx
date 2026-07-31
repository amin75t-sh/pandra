import { Box, Dialog, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { PrimaryButton } from './Buttons'
import { toFa } from '../../utils/faDigits'

interface LevelUpModalProps {
  open: boolean
  level: number | null
  onClose: () => void
}

/**
 * Celebratory state shown once when an award crosses a level threshold
 * (`leveledUp = true`). Amber — the palette's XP/achievement accent.
 */
export function LevelUpModal({ open, level, onClose }: LevelUpModalProps) {
  return (
    <Dialog
      open={open && level != null}
      onClose={onClose}
      slotProps={{ paper: { sx: { borderRadius: '22px', p: '26px 22px', maxWidth: 320, textAlign: 'center', bgcolor: tokens.bg } } }}
    >
      <Box aria-hidden="true" sx={{ fontSize: 46, lineHeight: 1, mb: '10px' }}>🎉</Box>
      <Typography component="h2" sx={{ m: 0, fontSize: 20, fontWeight: 800, color: tokens.tealDark }}>
        سطح جدید!
      </Typography>
      <Typography sx={{ mt: '8px', mb: '20px', fontSize: 14, color: tokens.muted }}>
        به سطح {toFa(level ?? 0)} رسیدی. عالی پیش می‌روی!
      </Typography>
      <PrimaryButton onClick={onClose}>ادامه</PrimaryButton>
    </Dialog>
  )
}
