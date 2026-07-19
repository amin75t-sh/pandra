import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { cn } from '../../utils/cn'
import type { IconName } from '../icons/AppIcon'
import { AppIcon } from '../icons/AppIcon'

export type ChipVariant = 'default' | 'origin' | 'live' | 'xp' | 'reward'

export interface ChipProps {
  icon?: IconName
  children: ReactNode
  variant?: ChipVariant
}

const PALETTE: Record<ChipVariant, { bg: string; color: string; border: string }> = {
  default: {
    bg: tokens.aquaPale,
    color: tokens.muted,
    border: tokens.border,
  },
  origin: {
    bg: tokens.aquaPale,
    color: '#0b5f59',
    border: 'rgba(15, 118, 110, 0.25)',
  },
  live: {
    bg: 'rgba(22, 163, 74, 0.12)',
    color: '#16a34a',
    border: 'rgba(22, 163, 74, 0.30)',
  },
  xp: {
    bg: tokens.aquaSoft,
    color: '#0b5f59',
    border: tokens.border,
  },
  reward: {
    bg: 'rgba(217, 119, 6, 0.14)',
    color: '#d97706',
    border: 'rgba(217, 119, 6, 0.30)',
  },
}

/**
 * Small bordered pill — the `.day-chip` / `.road-chip` / `.lib-chip` family
 * repeated across home, roadmap, and profile. Variants match the design's
 * tonal states (origin, live, xp, reward).
 */
export function Chip({ icon, children, variant = 'default' }: ChipProps) {
  const tone = PALETTE[variant]
  return (
    <Box
      className={cn('ta-chip', `ta-chip--${variant}`)}
      component="span"
      sx={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '4px',
        py: 0.5,
        px: 1,
        borderRadius: '8px',
        border: `1px solid ${tone.border}`,
        backgroundColor: tone.bg,
        color: tone.color,
        fontSize: 10,
        fontWeight: 600,
        whiteSpace: 'nowrap',
      }}
    >
      {icon && <AppIcon name={icon} sx={{ width: 12, height: 12, '& svg': { width: 12, height: 12 } }} />}
      <span>{children}</span>
    </Box>
  )
}
