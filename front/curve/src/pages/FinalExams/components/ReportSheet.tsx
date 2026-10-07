import { useState } from 'react'
import { Box, Button, Dialog, TextField, Typography } from '@mui/material'
import type { ReportReason } from '../../../shared/api/finalExamApi'
import { REPORT_REASON_LABELS } from '../../../shared/api/finalExamMappers'
import { tokens } from '../../../theme/tokens'

const REASONS = Object.keys(REPORT_REASON_LABELS) as ReportReason[]

export function ReportSheet({ open, busy, error, onSubmit, onClose }: {
  open: boolean; busy: boolean; error?: string | null
  onSubmit: (reason: ReportReason, note: string) => void; onClose: () => void
}) {
  const [reason, setReason] = useState<ReportReason | null>(null)
  const [note, setNote] = useState('')
  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="xs">
      <Box sx={{ p: '20px' }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, color: tokens.fg }}>گزارش اشتباه</Typography>
        <Box role="radiogroup" aria-label="نوع اشتباه" sx={{ display: 'grid', gap: '8px', mt: '14px' }}>
          {REASONS.map((r) => (
            <Button key={r} role="radio" aria-checked={reason === r}
              variant={reason === r ? 'contained' : 'outlined'} onClick={() => setReason(r)}>
              {REPORT_REASON_LABELS[r]}
            </Button>
          ))}
        </Box>
        <TextField fullWidth multiline minRows={2} sx={{ mt: '12px' }} value={note}
          onChange={(e) => setNote(e.target.value.slice(0, 500))} placeholder="توضیح (اختیاری) — اطلاعات شخصی ننویس" />
        {error && <Typography sx={{ color: tokens.error, fontSize: 12.5, mt: '8px' }}>{error}</Typography>}
        <Box sx={{ display: 'flex', gap: '8px', mt: '16px' }}>
          <Button fullWidth variant="contained" disabled={!reason || busy}
            onClick={() => reason && onSubmit(reason, note.trim())}>ارسال</Button>
          <Button fullWidth variant="outlined" disabled={busy} onClick={onClose}>انصراف</Button>
        </Box>
      </Box>
    </Dialog>
  )
}
