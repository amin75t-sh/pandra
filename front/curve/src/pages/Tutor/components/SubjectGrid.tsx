import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import type { SubjectInfo } from '../../../shared/api/tutorApi'
import { splitSubjectsByField } from '../../../shared/subjectFields'

export interface SubjectGridProps {
  subjects: SubjectInfo[]
  /** The learner's field (رشته), from the profile; puts its subjects first. */
  field: string | null | undefined
  onPick: (subject: string) => void
}

/**
 * The new-conversation subject picker: every subject visible at once as a
 * grid, the learner's own field first, instead of a 21-chip row that showed
 * four. Subjects with no indexed book (`available=false`) stay visible but
 * disabled, after the rest of their group.
 */
export function SubjectGrid({ subjects, field, onPick }: SubjectGridProps) {
  const byAvailability = (list: SubjectInfo[]) =>
    [...list].sort((a, b) => Number(b.available) - Number(a.available))
  const { mine, rest } = splitSubjectsByField(subjects, field)
  const groups = mine.length > 0
    ? [{ title: 'درس‌های رشتهٔ تو', items: byAvailability(mine) },
       { title: 'درس‌های دیگر', items: byAvailability(rest) }]
    : [{ title: null, items: byAvailability(rest) }]

  return (
    <Box sx={{ display: 'grid', gap: '16px' }}>
      {groups.filter((g) => g.items.length > 0).map((g) => (
        <Box key={g.title ?? 'all'} role="group" aria-label={g.title ?? 'درس‌ها'}>
          {g.title && (
            <Typography component="h3" sx={{ m: '0 0 8px', fontSize: 12, fontWeight: 800, color: tokens.navySoft }}>
              {g.title}
            </Typography>
          )}
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px' }}>
            {g.items.map((s) => (
              <Box
                key={s.subject}
                component="button"
                type="button"
                disabled={!s.available}
                onClick={() => s.available && onPick(s.subject)}
                sx={{
                  minHeight: 48,
                  px: '8px',
                  py: '10px',
                  border: `1px solid ${tokens.primaryLow}`,
                  borderRadius: '14px',
                  backgroundColor: tokens.surface,
                  color: s.available ? tokens.fg : tokens.muted,
                  fontFamily: 'inherit',
                  fontSize: 13,
                  fontWeight: 700,
                  lineHeight: 1.5,
                  cursor: s.available ? 'pointer' : 'not-allowed',
                  opacity: s.available ? 1 : 0.5,
                  '&:hover:not(:disabled)': { borderColor: tokens.teal },
                  '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                }}
              >
                {s.subject}
              </Box>
            ))}
          </Box>
        </Box>
      ))}
    </Box>
  )
}
