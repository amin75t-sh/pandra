import { InputAdornment, TextField, Typography } from '@mui/material'

interface Props {
  value: string
  onChange: (v: string) => void
  helperText?: string
  error?: boolean
  onEnter?: () => void
}

/** Mobile-number field with a +۹۸ adornment, matching the design. */
export function PhoneField({ value, onChange, helperText, error, onEnter }: Props) {
  return (
    <TextField
      fullWidth
      label="شماره تماس"
      placeholder="۰۹۱۲ ۳۴۵ ۶۷۸۹"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') onEnter?.()
      }}
      error={error}
      helperText={helperText}
      slotProps={{
        htmlInput: { inputMode: 'tel', style: { direction: 'ltr', textAlign: 'right' } },
        input: {
          endAdornment: (
            <InputAdornment position="end">
              <Typography sx={{ fontWeight: 600, color: 'text.secondary', direction: 'ltr' }}>
                ۹۸+
              </Typography>
            </InputAdornment>
          ),
        },
      }}
    />
  )
}
