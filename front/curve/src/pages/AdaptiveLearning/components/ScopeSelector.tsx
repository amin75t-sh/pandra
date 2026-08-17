import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import type { LearningScope } from '../../../shared/types/adaptiveLearning'

interface ScopeOption {
  value: LearningScope
  title: string
  hint: string
  enabled: boolean
}

const OPTIONS: ScopeOption[] = [
  { value: 'topic', title: 'یک موضوع', hint: 'یک بخش مشخص از یک فصل را یاد بگیر', enabled: true },
  { value: 'subject', title: 'یک درس کامل', hint: 'به‌زودی — همهٔ فصل‌های یک درس', enabled: false },
  {
    value: 'multi_subject',
    title: 'چند درس با هم',
    hint: 'به‌زودی — برنامهٔ ترکیبی چند درس',
    enabled: false,
  },
]

interface Props {
  value: LearningScope
  onChange: (v: LearningScope) => void
}

/** v1 only supports `topic` — subject/multi_subject are visibly disabled with
 * a «به‌زودی» hint rather than hidden, per the plan's Global Constraints. */
export function ScopeSelector({ value, onChange }: Props) {
  return (
    <Box role="radiogroup" aria-label="محدودهٔ یادگیری" sx={{ display: 'grid', gap: '8px' }}>
      {OPTIONS.map((opt) => {
        const active = value === opt.value
        return (
          <Box
            key={opt.value}
            component="button"
            type="button"
            role="radio"
            aria-checked={active}
            aria-disabled={!opt.enabled}
            disabled={!opt.enabled}
            onClick={() => opt.enabled && onChange(opt.value)}
            sx={{
              display: 'grid',
              gridTemplateColumns: '1fr auto',
              alignItems: 'center',
              textAlign: 'start',
              p: '14px',
              borderRadius: tokens.radiusSm + 'px',
              border: `1px solid ${active ? tokens.teal : tokens.border}`,
              backgroundColor: active ? tokens.aquaPale : tokens.surface,
              color: opt.enabled ? tokens.fg : tokens.muted,
              cursor: opt.enabled ? 'pointer' : 'not-allowed',
              opacity: opt.enabled ? 1 : 0.65,
              fontFamily: 'inherit',
              '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
            }}
          >
            <Box>
              <Typography component="strong" sx={{ display: 'block', fontSize: 13, fontWeight: 800 }}>
                {opt.title}
              </Typography>
              <Typography sx={{ fontSize: 11, color: tokens.muted, mt: '2px' }}>{opt.hint}</Typography>
            </Box>
            {!opt.enabled && (
              <Box
                sx={{
                  fontSize: 11,
                  fontWeight: 700,
                  px: '8px',
                  py: '3px',
                  borderRadius: '99px',
                  backgroundColor: tokens.amberSoft,
                  color: tokens.amberText,
                  flex: 'none',
                }}
              >
                به‌زودی
              </Box>
            )}
            {active && opt.enabled && (
              <Box
                aria-hidden="true"
                sx={{
                  width: 20,
                  height: 20,
                  borderRadius: '50%',
                  backgroundColor: tokens.teal,
                  color: tokens.accentOn,
                  display: 'grid',
                  placeItems: 'center',
                  fontSize: 12,
                  flex: 'none',
                }}
              >
                ✓
              </Box>
            )}
          </Box>
        )
      })}
    </Box>
  )
}
