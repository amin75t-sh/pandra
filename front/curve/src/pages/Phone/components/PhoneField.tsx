import { TextField } from '@mui/material'

interface Props {
  value: string
  onChange: (v: string) => void
  helperText?: string
  error?: boolean
  onEnter?: () => void
}

/** Mobile-number field for the local (۰۹…) number. */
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
        htmlInput: { inputMode: 'tel', dir: 'ltr' },
      }}
    />
  )
}
