import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { cn } from '../../../utils/cn'
import { useRovingTabs } from '../../../shared/hooks/useRovingTabs'

export type FilterValue = 'all' | 'active' | 'done'

export interface FilterTabsProps {
  value: FilterValue
  onChange: (v: FilterValue) => void
}

const TABS: { key: FilterValue; label: string }[] = [
  { key: 'all', label: 'همه' },
  { key: 'active', label: 'در حال انجام' },
  { key: 'done', label: 'تکمیل‌شده' },
]

/** Horizontally-scrollable filter row — `.lib-filters` / `.lib-filter`. */
export function FilterTabs({ value, onChange }: FilterTabsProps) {
  const activeIndex = Math.max(0, TABS.findIndex((t) => t.key === value))
  const { containerRef, onKeyDown } = useRovingTabs(TABS.length, (i) => onChange(TABS[i].key))

  return (
    <Box
      ref={containerRef}
      className="ta-lib-filters"
      role="tablist"
      sx={{
        display: 'flex',
        gap: '6px',
        mb: '12px',
        overflowX: 'auto',
        scrollbarWidth: 'none',
        '&::-webkit-scrollbar': { display: 'none' },
      }}
    >
      {TABS.map((t, i) => {
        const active = value === t.key
        return (
          <Box
            key={t.key}
            component="button"
            type="button"
            role="tab"
            aria-selected={active}
            tabIndex={i === activeIndex ? 0 : -1}
            onKeyDown={(e) => onKeyDown(e, i)}
            onClick={() => onChange(t.key)}
            className={cn('ta-lib-filter', active && 'active')}
            sx={{
              flex: 'none',
              px: '13px',
              py: '7px',
              border: '1px solid',
              borderColor: active ? tokens.fg : tokens.border,
              borderRadius: '99px',
              backgroundColor: active ? tokens.fg : tokens.surface,
              color: active ? tokens.accentOn : tokens.muted,
              fontSize: 11,
              fontWeight: 600,
              cursor: 'pointer',
              boxShadow: 'none',
              '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
            }}
          >
            {t.label}
          </Box>
        )
      })}
    </Box>
  )
}
