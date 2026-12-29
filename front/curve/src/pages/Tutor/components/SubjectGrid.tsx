import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { SubjectIcon } from '../../../shared/icons/LineIcon'
import type { SubjectInfo } from '../../../shared/api/tutorApi'
import { splitSubjectsByField } from '../../../shared/subjectFields'

export interface SubjectGridProps {
  subjects: SubjectInfo[]
  /** The learner's field (رشته), from the profile; puts its subjects first. */
  field: string | null | undefined
  /** Primary learners have no رشته: show the server-filtered ready subjects only. */
  primary?: boolean
  onPick: (subject: string) => void
}

/**
 * The new-conversation subject picker: the subjects of the learner's own grade
 * and رشته (`for_learner`, decided server-side from the book registry), as one
 * grid in study order. Other grades' and رشته's subjects are not offered — the
 * tutor answers from the learner's own books. When the profile has no grade
 * (`for_learner` null) every available subject is shown, the رشته's first.
 */
export function SubjectGrid({ subjects, field, primary = false, onPick }: SubjectGridProps) {
  const available = subjects.filter((s) => s.available && s.for_learner !== false)
  const mine = available.filter((s) => s.for_learner)
  if (primary) {
    const primaryItems = available.filter((s) => s.for_learner !== false)
    return (
      <Box
        role="group"
        aria-label="درس‌ها"
        sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '10px' }}
      >
        {primaryItems.map((s) => (
          <Box
            key={s.subject}
            component="button"
            type="button"
            onClick={() => onPick(s.subject)}
            sx={{
              minHeight: 84, px: '8px', py: '12px', display: 'flex', flexDirection: 'column',
              alignItems: 'center', justifyContent: 'center', gap: '6px',
              border: `1px solid ${tokens.primaryLow}`, borderRadius: '14px',
              backgroundColor: tokens.surface, color: tokens.fg, fontFamily: 'inherit',
              fontSize: 13.5, fontWeight: 700, lineHeight: 1.5, cursor: 'pointer',
              transition: 'border-color .15s ease, background-color .15s ease',
              '&:hover': { borderColor: tokens.teal, backgroundColor: tokens.primaryLow },
              '&:active': { transform: 'scale(.98)' },
              '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
            }}
          >
            <Box component="span" sx={{ color: tokens.accent, display: 'flex' }}><SubjectIcon subject={s.subject_en || s.subject} size={26} /></Box>
            {s.subject}
          </Box>
        ))}
      </Box>
    )
  }
  const { mine: inField, rest } = splitSubjectsByField(mine.length > 0 ? mine : available, field)
  const items = [...inField, ...rest]

  return (
    <Box
      role="group"
      aria-label="درس‌ها"
      sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '10px' }}
    >
      {items.map((s) => (
        <Box
          key={s.subject}
          component="button"
          type="button"
          onClick={() => onPick(s.subject)}
          sx={{
            minHeight: 84,
            px: '8px',
            py: '12px',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '6px',
            border: `1px solid ${tokens.primaryLow}`,
            borderRadius: '14px',
            backgroundColor: tokens.surface,
            color: tokens.fg,
            fontFamily: 'inherit',
            fontSize: 13.5,
            fontWeight: 700,
            lineHeight: 1.5,
            cursor: 'pointer',
            transition: 'border-color .15s ease, background-color .15s ease',
            '&:hover': { borderColor: tokens.teal, backgroundColor: tokens.primaryLow },
            '&:active': { transform: 'scale(.98)' },
            '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
          }}
        >
          <Box component="span" sx={{ color: tokens.accent, display: 'flex' }}><SubjectIcon subject={s.subject_en || s.subject} size={26} /></Box>
          {s.subject}
        </Box>
      ))}
    </Box>
  )
}
