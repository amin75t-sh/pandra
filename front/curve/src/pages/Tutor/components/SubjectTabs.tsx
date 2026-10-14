import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { cn } from '../../../utils/cn'
import { useRovingTabs } from '../../../shared/hooks/useRovingTabs'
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
  const activeIndex = Math.max(0, ordered.findIndex((s) => s.subject === value))
  const { containerRef, onKeyDown } = useRovingTabs(ordered.length, (i) => {
    const target = ordered[i]
    if (target && target.available) onChange(target.subject)
  })

  return (
    <Box
      ref={containerRef}
      className="ta-subject-filters"
      role="tablist"
      aria-label="انتخاب درس"
      sx={{
        display: 'flex',
        gap: '8px',
        mb: '16px',
        overflowX: 'auto',
        scrollbarWidth: 'none',
        '&::-webkit-scrollbar': { display: 'none' },
      }}
    >
      {ordered.map((s, i) => {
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
            // Roving tabindex: only the active tab (or the first, before any
            // selection) is a Tab stop; the rest are reached via arrow keys.
            tabIndex={i === activeIndex ? 0 : -1}
            onKeyDown={(e) => onKeyDown(e, i)}
            onClick={() => !disabled && onChange(s.subject)}
            className={cn('ta-subject-filter', active && 'active')}
            sx={{
              flex: 'none',
              minWidth: 76,
              px: '16px',
              py: '8px',
              border: '1px solid',
              borderColor: active ? tokens.tealDark : 'transparent',
              borderRadius: '9999px',
              backgroundColor: active ? tokens.tealDark : tokens.primaryLow,
              // accent on primaryLow is 2.9:1; accentMuted clears 4.5:1.
              color: active ? tokens.accentOn : disabled ? tokens.muted : tokens.accentMuted,
              fontSize: 14,
              fontWeight: 700,
              cursor: disabled ? 'not-allowed' : 'pointer',
              opacity: disabled ? 0.5 : 1,
              boxShadow: 'none',
              '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
            }}
          >
            {s.subject}
          </Box>
        )
      })}
    </Box>
  )
}
