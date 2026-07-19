import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { cn } from '../../../utils/cn'
import type { SubjectInfo } from '../../../shared/api/tutorApi'

export interface SubjectTabsProps {
  subjects: SubjectInfo[]
  value: string | null
  onChange: (subject: string) => void
}

/**
 * Horizontally-scrollable subject picker for the tutor chat scope. Mirrors the
 * Roadmap FilterTabs styling for consistency. Subjects marked `available=false`
 * (no indexed book in the corpus) render disabled — we never let a student open
 * a chat we have no content to ground.
 */
export function SubjectTabs({ subjects, value, onChange }: SubjectTabsProps) {
  return (
    <Box
      className="ta-subject-filters"
      role="tablist"
      aria-label="انتخاب درس"
      sx={{
        display: 'flex',
        gap: '6px',
        mb: '12px',
        overflowX: 'auto',
        scrollbarWidth: 'none',
        '&::-webkit-scrollbar': { display: 'none' },
      }}
    >
      {subjects.map((s) => {
        const active = value === s.subject
        const disabled = !s.available
        return (
          <Box
            key={s.subject}
            component="button"
            type="button"
            role="tab"
            aria-selected={active}
            aria-disabled={disabled}
            disabled={disabled}
            onClick={() => !disabled && onChange(s.subject)}
            className={cn('ta-subject-filter', active && 'active')}
            sx={{
              flex: 'none',
              px: '13px',
              py: '7px',
              border: '1px solid',
              borderColor: active ? tokens.fg : tokens.border,
              borderRadius: '99px',
              backgroundColor: active ? tokens.fg : '#ffffff',
              color: active ? '#ffffff' : disabled ? tokens.muted : tokens.fg,
              fontSize: 11,
              fontWeight: 600,
              cursor: disabled ? 'not-allowed' : 'pointer',
              opacity: disabled ? 0.5 : 1,
              boxShadow: 'none',
            }}
          >
            {s.subject}
          </Box>
        )
      })}
    </Box>
  )
}
