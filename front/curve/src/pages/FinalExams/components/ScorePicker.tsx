import { Box, Typography } from '@mui/material'
import { formatScore, scoreSteps } from '../../../shared/api/finalExamMappers'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'

/** Self-grade one question in quarter points, 0 … بارم. */
export function ScorePicker({ max, value, disabled, onPick }: {
  max: number; value: number | null; disabled?: boolean; onPick: (score: number) => void
}) {
  return (
    <Box sx={{ minWidth: 0 }}>
      <Typography sx={{ fontSize: 12, color: tokens.muted, mb: '6px' }}>
        با پاسخ رسمی مقایسه کن؛ چند نمره می‌گیری؟
      </Typography>
      <Box role="radiogroup" aria-label="نمرهٔ خودت" sx={{ display: 'flex', gap: '6px', overflowX: 'auto', pb: '4px' }}>
        {scoreSteps(max).map((s) => {
          const on = value !== null && Math.abs(value - s) < 1e-9
          return (
            <Box key={s} component="button" type="button" role="radio" aria-checked={on}
              disabled={disabled} onClick={() => onPick(s)}
              sx={{
                flex: 'none', minWidth: 44, height: 36, px: '10px', borderRadius: '18px',
                border: `1px solid ${on ? tokens.accent : tokens.border}`,
                backgroundColor: on ? tokens.accent : tokens.surface,
                color: on ? tokens.accentOn : tokens.fg, fontSize: 13, fontWeight: 700,
                cursor: disabled ? 'default' : 'pointer', fontFamily: 'inherit',
              }}>
              {toFa(formatScore(s))}
            </Box>
          )
        })}
      </Box>
    </Box>
  )
}
