import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import type { SxProps } from '@mui/material'
import type { Theme } from '@mui/material/styles'
import { tokens } from '../../theme/tokens'
import { cn } from '../../utils/cn'

export interface CardProps {
  children: ReactNode
  /** Extra class for variant selection (e.g. "goal-hero", "insight-card"). */
  className?: string
  /** Padding shorthand; maps the design's common paddings. */
  p?: number | string
  /** Override the surface color (defaults to white). */
  surface?: string
  /** Layout/spacing overrides merged last. */
  sx?: SxProps<Theme>
}

/**
 * Flat surface — 1px border, no elevation. The design's "native flat layer":
 * surfaces are separated by tone and border, never shadow.
 */
export function Card({ children, className, p = 2, surface = tokens.surface, sx }: CardProps) {
  return (
    <Box
      className={cn('ta-card', className)}
      sx={{
        backgroundColor: surface,
        border: `1px solid ${tokens.border}`,
        borderRadius: `${tokens.radiusLg}px`,
        boxShadow: 'none',
        p,
        ...sx,
      }}
    >
      {children}
    </Box>
  )
}
