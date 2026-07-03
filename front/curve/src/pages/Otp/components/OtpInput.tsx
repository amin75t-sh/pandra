import { useRef } from 'react'
import { Box } from '@mui/material'
import { styled } from '@mui/material/styles'
import { toFa, toEn } from '../../../utils/faDigits'

const Cell = styled('input')(({ theme }) => ({
  width: 52,
  height: 60,
  textAlign: 'center',
  fontSize: 24,
  fontWeight: 600,
  fontFamily: theme.typography.fontFamily,
  color: theme.palette.text.primary,
  borderRadius: 12,
  border: `1px solid ${theme.palette.divider}`,
  outline: 'none',
  background: theme.palette.background.paper,
  transition: 'border-color .15s, box-shadow .15s',
  '&:focus': {
    borderColor: theme.palette.primary.main,
    boxShadow: `0 0 0 2px ${theme.palette.primary.main}22`,
  },
}))

interface Props {
  length?: number
  value: string // ASCII digits, up to `length`
  onChange: (v: string) => void
  onComplete?: (v: string) => void
}

/** Boxed OTP entry (5 cells). Stores ASCII digits, displays Persian. */
export function OtpInput({ length = 5, value, onChange, onComplete }: Props) {
  const refs = useRef<Array<HTMLInputElement | null>>([])
  const chars = Array.from({ length }, (_, i) => value[i] ?? '')

  function setAt(i: number, digit: string) {
    const arr = chars.slice()
    arr[i] = digit
    const next = arr.join('').slice(0, length)
    onChange(next)
    if (next.length === length) onComplete?.(next)
  }

  return (
    <Box sx={{ display: 'flex', gap: 1.25, direction: 'ltr', justifyContent: 'center' }}>
      {chars.map((c, i) => (
        <Cell
          key={i}
          ref={(el) => {
            refs.current[i] = el
          }}
          inputMode="numeric"
          maxLength={1}
          value={c ? toFa(c) : ''}
          onChange={(e) => {
            const digit = toEn(e.target.value).replace(/\D/g, '').slice(-1)
            setAt(i, digit)
            if (digit && i < length - 1) refs.current[i + 1]?.focus()
          }}
          onKeyDown={(e) => {
            if (e.key === 'Backspace' && !chars[i] && i > 0) refs.current[i - 1]?.focus()
          }}
        />
      ))}
    </Box>
  )
}
