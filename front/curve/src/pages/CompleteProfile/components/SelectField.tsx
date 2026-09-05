import {
  Box,
  InputAdornment,
  MenuItem,
  TextField,
  Typography,
} from '@mui/material'
import { HugeiconsIcon } from '@hugeicons/react'
import type { IconSvgElement } from '@hugeicons/react'
import { tokens } from '../../../theme/tokens'

export interface SelectOption {
  value: string
  label: string
  /** Muted subtitle shown under the label in the open menu (e.g. skill-level detail). */
  description?: string
}

interface Props {
  label: string
  icon: IconSvgElement
  value: string
  onChange: (v: string) => void
  options: SelectOption[]
  placeholder: string
  error?: boolean
  optional?: boolean
}

/** Grade/field dropdown on the complete-profile screen — same input shell as NameField/PhoneField. */
export function SelectField({ label, icon, value, onChange, options, placeholder, error, optional }: Props) {
  return (
    <Box sx={{ mt: 2 }}>
      <Typography
        variant="body2"
        sx={{ fontSize: 14, fontWeight: 400, mb: 1 }}
      >
        {label}
        {optional && (
          <Box component="span" sx={{ fontSize: 11, color: tokens.faint }}>
            {' '}(اختیاری)
          </Box>
        )}
      </Typography>

      <TextField
        select
        fullWidth
        value={value}
        onChange={(e) => onChange(e.target.value)}
        error={error}
        slotProps={{
          select: {
            displayEmpty: true,
            renderValue: (selected) => {
              const raw = selected as string
              const text = raw ? options.find((o) => o.value === raw)?.label ?? raw : placeholder
              return (
                <Box
                  component="span"
                  sx={{
                    color: raw ? 'inherit' : tokens.faint,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    display: 'block',
                  }}
                >
                  {text}
                </Box>
              )
            },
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
                    <HugeiconsIcon icon={icon} size={20} color={tokens.muted} />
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

          '& .MuiSelect-select': {
            px: 2,
            textAlign: 'start',
            fontSize: 15,
            display: 'flex',
            alignItems: 'center',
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
      >
        {options.map((option) => (
          <MenuItem
            key={option.value}
            value={option.value}
            sx={{ whiteSpace: 'normal', py: 1, display: 'block' }}
          >
            <Box sx={{ fontSize: 14, fontWeight: 500 }}>{option.label}</Box>
            {option.description && (
              <Box sx={{ fontSize: 12, color: tokens.faint, mt: 0.25 }}>
                {option.description}
              </Box>
            )}
          </MenuItem>
        ))}
      </TextField>
    </Box>
  )
}
