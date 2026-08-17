import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { SecondaryButton } from './Buttons'

interface Props {
  message: string
  onRetry?: () => void
  /** Shown instead of the retry button when there's nothing to retry. */
  hint?: string
}

/**
 * A failed load, with a way out.
 *
 * Screens previously either showed a transient toast (gone in 1.7s, leaving a
 * blank page) or nothing at all. This states what went wrong and offers the one
 * action that can fix it.
 */
export function ErrorState({ message, onRetry, hint }: Props) {
  return (
    <Box
      role="alert"
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: '12px',
        textAlign: 'center',
        p: '28px 18px',
        border: `1px dashed ${tokens.border}`,
        borderRadius: '16px',
        backgroundColor: tokens.surface,
      }}
    >
      <Typography sx={{ fontSize: 13, fontWeight: 700 }}>{message}</Typography>
      {hint && (
        <Typography sx={{ color: tokens.muted, fontSize: 11 }}>{hint}</Typography>
      )}
      {onRetry && (
        <SecondaryButton onClick={onRetry} sx={{ maxWidth: 180 }}>
          تلاش دوباره
        </SecondaryButton>
      )}
    </Box>
  )
}

/**
 * The "nothing here yet" counterpart — used where a real backend simply has no
 * rows, so the screen reads as empty-by-truth rather than broken.
 */
export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: '8px',
        textAlign: 'center',
        p: '28px 18px',
        color: tokens.muted,
      }}
    >
      <Typography sx={{ fontSize: 13, fontWeight: 700, color: tokens.fg }}>{title}</Typography>
      {hint && <Typography sx={{ fontSize: 11 }}>{hint}</Typography>}
    </Box>
  )
}
