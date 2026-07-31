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
 * a chat we have no content to ground. Available subjects lead; disabled ones
 * sink to the end so a student's real choices sit first.
 */
export function SubjectTabs({ subjects, value, onChange }: SubjectTabsProps) {
  // Available first, disabled last — stable within each group.
  const ordered = [...subjects].sort((a, b) => Number(b.available) - Number(a.available))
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
      {ordered.map((s) => {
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
              px: '16px',
              py: '9px',
              border: '1px solid',
              borderColor: active ? tokens.fg : tokens.border,
              borderRadius: '99px',
              backgroundColor: active ? tokens.fg : '#ffffff',
              color: active ? '#ffffff' : disabled ? tokens.muted : tokens.fg,
              fontSize: 14,
              fontWeight: 700,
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
