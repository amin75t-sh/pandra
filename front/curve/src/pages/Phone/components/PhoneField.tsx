import {
  Box,
  InputAdornment,
  TextField,
  Typography,
} from '@mui/material'
import CallOutlinedIcon from '@mui/icons-material/CallOutlined'
import { tokens } from '../../../theme/tokens'

interface Props {
  value: string
  onChange: (v: string) => void
  helperText?: string
  error?: boolean
  onEnter?: () => void
}

export function PhoneField({
  value,
  onChange,
  helperText,
  error,
  onEnter,
}: Props) {
  return (
    <Box>
      <Typography
        variant="body2"
        sx={{ fontSize: 14, fontWeight: 400, mb: 1 }}
      >
        شماره تماس
      </Typography>

      <TextField
        fullWidth
        placeholder="مثال: ۰۹۱۲۳۳۳۳۳۳۳"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') onEnter?.()
        }}
        error={error}
        helperText={helperText}
        slotProps={{
          htmlInput: {
            inputMode: 'tel',
            dir: 'ltr',
            autoComplete: 'off',
          },
          input: {
            startAdornment: (
              <InputAdornment position="start" sx={{ mr: 0 }}>
                <Box
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    height: 54,
                  }}
                >
                  <Box
                    sx={{
                      width: 52,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <CallOutlinedIcon
                      sx={{ fontSize: 22, color: tokens.muted }}
                    />
                  </Box>

                  <Box
                    sx={{
                      width: '1px',
                      height: 28,
                      bgcolor: tokens.border,
                    }}
                  />
                </Box>
              </InputAdornment>
            ),
          },
        }}
        sx={{
          '& .MuiOutlinedInput-root': {
            height: 54,
            borderRadius: `${tokens.radiusSm}px`,
            p: 0,
            overflow: 'hidden',
          },

          '& .MuiOutlinedInput-input': {
            px: 2,
            textAlign: 'left',
            fontSize: 15,
          },

          // Chromium ignores autoComplete="off" on phone-shaped fields and still
          // paints its own light-blue autofill background, overriding ours —
          // this trick swaps it back via an absurdly long background transition.
          '& input:-webkit-autofill': {
            WebkitBoxShadow: `0 0 0 1000px ${tokens.surface} inset`,
            WebkitTextFillColor: tokens.fg,
            transition: 'background-color 9999s ease-in-out 0s',
          },

          '& .MuiOutlinedInput-notchedOutline': {
            borderColor: tokens.border,
          },

          '&:hover .MuiOutlinedInput-notchedOutline': {
            borderColor: tokens.borderStrong,
          },

          '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
            borderColor: tokens.accent,
          },
        }}
      />
    </Box>
  )
}