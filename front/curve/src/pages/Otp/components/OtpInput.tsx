import { useEffect, useRef } from 'react'
import { Box } from '@mui/material'
import { styled } from '@mui/material/styles'
import { toFa, toEn } from '../../../utils/faDigits'

const Cell = styled('input')(({ theme }) => ({
  width: 47,
  height: 48,
  textAlign: 'center',
  fontSize: 20,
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
  /** Focus the first empty cell on mount. */
  autoFocus?: boolean
}

/**
 * Boxed OTP entry (5 cells). Stores ASCII digits, displays Persian.
 *
 * Handles the three ways a code actually arrives:
 *  - typed one digit at a time (advances, and Backspace walks back)
 *  - pasted whole, into any cell (distributed across the remaining cells)
 *  - autofilled from an SMS — `autocomplete="one-time-code"` on the first cell
 *    is what iOS/Android surface the keyboard suggestion for, and a multi-digit
 *    autofill lands in one field, so it's handled by the same paste path.
 */
export function OtpInput({ length = 5, value, onChange, onComplete, autoFocus }: Props) {
  const refs = useRef<Array<HTMLInputElement | null>>([])
  const chars = Array.from({ length }, (_, i) => value[i] ?? '')

  useEffect(() => {
    if (autoFocus) refs.current[0]?.focus()
  }, [autoFocus])

  function commit(next: string) {
    const clipped = next.slice(0, length)
    onChange(clipped)
    if (clipped.length === length) onComplete?.(clipped)
    return clipped
  }

  function setAt(i: number, digit: string) {
    const arr = chars.slice()
    arr[i] = digit
    commit(arr.join(''))
  }

  /** Write `digits` starting at cell `start`, then park focus sensibly. */
  function fill(start: number, digits: string) {
    if (!digits) return
    const arr = chars.slice()
    for (let d = 0; d < digits.length && start + d < length; d++) {
      arr[start + d] = digits[d]
    }
    const next = commit(arr.join(''))
    const landed = Math.min(start + digits.length, length - 1)
    refs.current[next.length >= length ? length - 1 : landed]?.focus()
  }

  return (
    <Box dir="ltr" sx={{ display: 'flex', gap: '12px', justifyContent: 'center' }}>
      {chars.map((c, i) => (
        <Cell
          key={i}
          ref={(el) => {
            refs.current[i] = el
          }}
          inputMode="numeric"
          // Only the first cell advertises one-time-code: platforms fill the
          // focused field with the *whole* code, and declaring it on all five
          // makes some browsers offer the suggestion per-box.
          autoComplete={i === 0 ? 'one-time-code' : 'off'}
          aria-label={`رقم ${toFa(i + 1)} از ${toFa(length)}`}
          // Not maxLength={1}: a pasted or autofilled code must be allowed to
          // arrive as one multi-character value before we redistribute it.
          value={c ? toFa(c) : ''}
          onChange={(e) => {
            const digits = toEn(e.target.value).replace(/\D/g, '')
            if (digits.length > 1) {
              fill(i, digits)          // autofill / multi-digit input
              return
            }
            const digit = digits.slice(-1)
            setAt(i, digit)
            if (digit && i < length - 1) refs.current[i + 1]?.focus()
          }}
          onPaste={(e) => {
            e.preventDefault()
            fill(i, toEn(e.clipboardData.getData('text')).replace(/\D/g, ''))
          }}
          onFocus={(e) => e.currentTarget.select()}
          onKeyDown={(e) => {
            if (e.key === 'Backspace' && !chars[i] && i > 0) {
              refs.current[i - 1]?.focus()
            }
            // Arrow keys move between cells — expected of a segmented field.
            if (e.key === 'ArrowLeft' && i > 0) refs.current[i - 1]?.focus()
            if (e.key === 'ArrowRight' && i < length - 1) refs.current[i + 1]?.focus()
          }}
        />
      ))}
    </Box>
  )
}
