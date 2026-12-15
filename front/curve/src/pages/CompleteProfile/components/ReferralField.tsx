import { Box, Button, TextField, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'

export type ReferralStatus = 'idle' | 'checking' | 'valid' | { error: string }

interface Props {
  value: string
  onChange: (v: string) => void
  status: ReferralStatus
  onBlur?: () => void
  onEnter?: () => void
  onClose?: () => void
}

/** Optional invite-code field on the complete-profile screen. Never shows who invited. */
export function ReferralField({ value, onChange, status, onBlur, onEnter, onClose }: Props) {
  const error = typeof status === 'object'
  return (
    <Box sx={{ mt: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
        <Typography variant="body2" sx={{ fontSize: 14, fontWeight: 400 }}>
          کد معرف (اختیاری)
        </Typography>
        {onClose && (
          <Button
            variant="text"
            size="small"
            onClick={onClose}
            sx={{ minWidth: 0, px: 0.5, py: 0, fontSize: 12.5, fontWeight: 600, color: tokens.muted }}
          >
            کد معرف ندارم
          </Button>
        )}
      </Box>

      <TextField
        fullWidth
        placeholder="مثال: ALI7K2"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onBlur={onBlur}
        onKeyDown={(e) => {
          if (e.key === 'Enter') onEnter?.()
        }}
        error={error}
        slotProps={{
          htmlInput: {
            autoComplete: 'off',
            autoCapitalize: 'characters',
            maxLength: 12,
            dir: 'ltr',
            'aria-label': 'کد معرف',
          },
        }}
        sx={{
          '& .MuiOutlinedInput-root': {
            height: 54,
            borderRadius: `${tokens.radiusSm}px`,
            overflow: 'hidden',
            backgroundColor: tokens.neutral1,
          },
          '& .MuiOutlinedInput-input': {
            px: 2,
            textAlign: 'start',
            fontSize: 15,
            letterSpacing: 1,
          },
          '& .MuiOutlinedInput-notchedOutline': { borderColor: tokens.borderStrong },
          '&:hover .MuiOutlinedInput-notchedOutline': { borderColor: tokens.borderStrong },
          '&.Mui-focused .MuiOutlinedInput-notchedOutline': { borderColor: tokens.borderStrong },
        }}
      />

      {status === 'valid' && (
        <Typography role="status" sx={{ fontSize: 13, mt: 0.75, color: tokens.accentStrong }}>
          ✓ کد معتبره. وقتی به سطح ۲ برسی، ۳۰ بامبوی اضافه می‌گیری.
        </Typography>
      )}
      {error && (
        <Typography role="alert" sx={{ fontSize: 13, mt: 0.75, color: 'error.main' }}>
          {status.error}
        </Typography>
      )}
    </Box>
  )
}
