import { Box, Typography } from '@mui/material'
import type { ImageReading } from '../../shared/api/tutorApi'
import { tokens } from '../../theme/tokens'

interface Props {
  reading: ImageReading
  sessionSubject: string
  onConfirm: () => void
  onSkip: () => void
  busy: boolean
}

/**
 * What the model read out of the student's image, shown before any answer.
 *
 * The verbatim quotes are the point of this card, not decoration: a wrong
 * summary reads plausibly, but a number that is not in the picture is obvious
 * to the person who took the photo. This is the system's main defence against
 * a confidently fabricated reading, so they render as distinct chips — easy
 * to scan against the photo — rather than folded into the prose.
 */
export function ImageReadingCard({ reading, sessionSubject, onConfirm, onSkip, busy }: Props) {
  // The chat is locked to one subject; an image from another one would send
  // retrieval into the wrong corpus slice. Say so and let the student decide.
  const subjectMismatch =
    reading.subject && sessionSubject && reading.subject !== sessionSubject
      ? `این تصویر به نظر «${reading.subject}» است، نه «${sessionSubject}».`
      : ''
  const pending = reading.status === 'pending'

  return (
    <Box
      sx={{
        mt: '4px',
        p: '12px 13px',
        border: `1px solid ${tokens.border}`,
        borderRadius: '13px',
        backgroundColor: tokens.surface,
      }}
    >
      <Typography sx={{ m: 0, fontSize: 11, fontWeight: 700, color: tokens.muted }}>
        از تصویر خواندم:
      </Typography>
      <Typography sx={{ m: '5px 0 0', fontSize: 12.5, lineHeight: 1.8, color: tokens.fg }}>
        {reading.reading}
      </Typography>

      {reading.verbatim.length > 0 && (
        <Box
          component="ul"
          sx={{ display: 'flex', flexWrap: 'wrap', gap: '6px', m: '9px 0 0', p: 0, listStyle: 'none' }}
        >
          {reading.verbatim.map((v, idx) => (
            <Box
              component="li"
              key={`${idx}-${v}`}
              sx={{
                px: '8px',
                py: '4px',
                border: `1px solid ${tokens.primaryLow}`,
                borderRadius: '8px',
                backgroundColor: tokens.accentPale,
                color: tokens.accentStrong,
                fontFamily: 'monospace',
                fontSize: 11.5,
                lineHeight: 1.6,
                // OCR'd text keeps its own reading order; @noflip stops the
                // RTL plugin turning this into `rtl`.
                direction: 'ltr /* @noflip */',
                unicodeBidi: 'plaintext',
              }}
            >
              {v}
            </Box>
          ))}
        </Box>
      )}

      {reading.unclear.length > 0 && (
        <Typography sx={{ m: '8px 0 0', fontSize: 11.5, color: tokens.muted }}>
          خوانا نبود: {reading.unclear.join('، ')}
        </Typography>
      )}

      {subjectMismatch && (
        <Typography
          sx={{
            m: '9px 0 0',
            px: '10px',
            py: '7px',
            border: `1px solid ${tokens.warningBorder}`,
            borderRadius: '9px',
            backgroundColor: tokens.warningPale,
            color: tokens.warningText,
            fontSize: 11.5,
            lineHeight: 1.7,
          }}
        >
          {subjectMismatch}
        </Typography>
      )}

      {pending ? (
        <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px', mt: '11px' }}>
          <Box
            component="button"
            type="button"
            onClick={onConfirm}
            disabled={busy}
            sx={{
              px: '13px', height: 34, border: 0, borderRadius: '10px',
              color: tokens.accentOn, backgroundColor: tokens.teal,
              fontWeight: 700, fontSize: 12,
              cursor: busy ? 'wait' : 'pointer', opacity: busy ? 0.7 : 1,
            }}
          >
            درست است
          </Box>
          <Box
            component="button"
            type="button"
            onClick={onSkip}
            disabled={busy}
            sx={{
              px: '13px', height: 34,
              border: `1px solid ${tokens.primaryLow}`, borderRadius: '10px',
              backgroundColor: tokens.surface, color: tokens.teal,
              fontWeight: 700, fontSize: 12,
              cursor: busy ? 'wait' : 'pointer', opacity: busy ? 0.7 : 1,
            }}
          >
            بی‌خیال
          </Box>
          <Typography component="span" sx={{ fontSize: 10.5, color: tokens.muted }}>
            اگر جایی اشتباه است، همین‌جا برایم بنویس.
          </Typography>
        </Box>
      ) : (
        <Typography sx={{ m: '10px 0 0', fontSize: 11, fontWeight: 700, color: tokens.muted }}>
          {reading.status === 'corrected'
            ? 'با اصلاح تو به‌روز شد.'
            : reading.status === 'skipped'
              ? 'تأیید نشد.'
              : 'تأیید شد.'}
        </Typography>
      )}
    </Box>
  )
}
