import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { TypingDots } from './TypingDots'

/** What the learner reads for each `status` phase the stream sends
 * (TutorService.post_message_stream). */
const PHASE_LABELS: Record<string, string> = {
  understanding: 'در حال درک سؤال…',
  searching: 'در حال جستجو در کتاب درسی…',
  writing: 'در حال نوشتن پاسخ…',
  thinking: 'در حال فکر کردن…',
  planning: 'در حال آماده‌کردن نقشه راه…',
  quizzing: 'در حال طراحی سؤال…',
  checking: 'در حال بررسی…',
}

/** Shown in an AI bubble before its first token: the current step as one
 * shimmering line that each new phase replaces. Falls back to the typing dots
 * before any status arrives, or for a phase this build doesn't know. */
export function StreamStatus({ phase }: { phase?: string }) {
  const label = phase ? PHASE_LABELS[phase] : undefined
  if (!label) return <TypingDots />
  return (
    <Box role="status" aria-live="polite" sx={{ py: '2px' }}>
      <Box
        key={phase}
        component="span"
        sx={{
          display: 'inline-block',
          fontSize: 13,
          fontWeight: 500,
          color: 'transparent',
          backgroundImage: `linear-gradient(90deg, ${tokens.muted} 0%, ${tokens.muted} 35%, ${tokens.fg} 50%, ${tokens.muted} 65%, ${tokens.muted} 100%)`,
          backgroundSize: '200% 100%',
          backgroundClip: 'text',
          WebkitBackgroundClip: 'text',
          animation: 'ta-rise 0.25s ease both, ta-shimmer 2.2s linear infinite',
        }}
      >
        {label}
      </Box>
    </Box>
  )
}
