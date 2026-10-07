import { Box, Button, Dialog, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'

/** Confirms the learner's one free exam for a subject — the choice is permanent. */
export function FreePickDialog({ open, subjectTitle, sessionLabel, busy, onConfirm, onClose }: {
  open: boolean; subjectTitle: string; sessionLabel: string; busy: boolean
  onConfirm: () => void; onClose: () => void
}) {
  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="xs">
      <Box sx={{ p: '20px' }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, color: tokens.fg }}>
          امتحان رایگان {subjectTitle}
        </Typography>
        <Typography sx={{ fontSize: 13.5, color: tokens.muted, mt: '8px', lineHeight: 1.9 }}>
          از هر درس یک امتحان را رایگان می‌توانی باز کنی. «{sessionLabel}» امتحان رایگانِ {subjectTitle} تو شود؟
          این انتخاب بعداً عوض نمی‌شود.
        </Typography>
        <Box sx={{ display: 'flex', gap: '8px', mt: '18px' }}>
          <Button fullWidth variant="contained" disabled={busy} onClick={onConfirm}>بله، همین را باز کن</Button>
          <Button fullWidth variant="outlined" disabled={busy} onClick={onClose}>فعلاً نه</Button>
        </Box>
      </Box>
    </Dialog>
  )
}
