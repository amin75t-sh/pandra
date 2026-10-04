import {
  Box,
  InputAdornment,
  TextField,
  Typography,
} from '@mui/material'
import { HugeiconsIcon } from '@hugeicons/react'
import { UserIcon } from '@hugeicons/core-free-icons'
import { tokens } from '../../../theme/tokens'

interface Props {
  value: string
  onChange: (v: string) => void
  error?: boolean
  onEnter?: () => void
  /** Defaults to the onboarding prompt; the account page passes a plain label. */
  label?: string
  placeholder?: string
}

/** Display-name field on the complete-profile screen — same shell as the login PhoneField. */
export function NameField({ value, onChange, error, onEnter, label = 'چی صدات کنم؟', placeholder = 'مثال: هری ' }: Props) {
  return (
    <Box sx={{ mt: 2 }}>
      <Typography
        variant="body2"
        sx={{ fontSize: 14, fontWeight: 400, mb: 1 }}
      >
        {label}
      </Typography>

      <TextField
        fullWidth
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') onEnter?.()
        }}
        error={error}
        slotProps={{
          htmlInput: {
            autoComplete: 'name',
            maxLength: 80,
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
                      width: 42,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <HugeiconsIcon icon={UserIcon} size={20} color={tokens.muted} />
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
            backgroundColor: tokens.neutral1,
          },

          '& .MuiOutlinedInput-input': {
            px: 2,
            textAlign: 'start',
            fontSize: 15,
          },

          '& input:-webkit-autofill': {
            WebkitBoxShadow: `0 0 0 1000px ${tokens.surface} inset`,
            WebkitTextFillColor: tokens.fg,
            transition: 'background-color 9999s ease-in-out 0s',
          },

          '& .MuiOutlinedInput-notchedOutline': {
            borderColor: tokens.borderStrong,
          },

          '&:hover .MuiOutlinedInput-notchedOutline': {
            borderColor: tokens.borderStrong,
          },

          '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
            borderColor: tokens.borderStrong,
          },
        }}
      />
    </Box>
  )
}
