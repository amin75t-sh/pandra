import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { cn } from '../../../utils/cn'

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
  return (
    <Box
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
      {TABS.map((t) => {
        const active = value === t.key
        return (
          <Box
            key={t.key}
            component="button"
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(t.key)}
            className={cn('ta-lib-filter', active && 'active')}
            sx={{
              flex: 'none',
              px: '13px',
              py: '7px',
              border: '1px solid',
              borderColor: active ? tokens.fg : tokens.border,
              borderRadius: '99px',
              backgroundColor: active ? tokens.fg : '#ffffff',
              color: active ? '#ffffff' : tokens.muted,
              fontSize: 11,
              fontWeight: 600,
              cursor: 'pointer',
              boxShadow: 'none',
            }}
          >
            {t.label}
          </Box>
        )
      })}
    </Box>
  )
}
