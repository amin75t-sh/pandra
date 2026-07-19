import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import type { IconName } from '../icons/AppIcon'
import { IconButton } from './IconButton'

export interface AppHeaderProps {
  title: ReactNode
  subtitle?: ReactNode
  /** Inline-start leading content (e.g. a greeting block) instead of a title. */
  leading?: ReactNode
  /** Trailing icon button config (icon + aria + onClick). */
  actionIcon?: IconName
  actionLabel?: string
  onAction?: () => void
  /** Tighter bottom margin for screens with dense content below. */
  compact?: boolean
}

/**
 * Standard screen header — title/subtitle on the inline-start, optional
 * trailing icon button on the inline-end. Matches the design's
 * `.screen-header` (48px tall, space-between).
 */
export function AppHeader({
  title,
  subtitle,
  leading,
  actionIcon,
  actionLabel,
  onAction,
  compact,
}: AppHeaderProps) {
  return (
    <Box
      component="header"
      className="ta-screen-header"
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        minHeight: 48,
        mb: compact ? 1 : 1.75,
      }}
    >
      {leading ?? (
        <Box>
          <Typography component="h1" className="ta-header-title" sx={{ m: 0, fontSize: 20, fontWeight: 800, letterSpacing: '-0.02em' }}>
            {title}
          </Typography>
          {subtitle && (
            <Typography className="ta-header-subtitle" sx={{ mt: '1px', color: 'text.secondary', fontSize: 12 }}>
              {subtitle}
            </Typography>
          )}
        </Box>
      )}
      {actionIcon && <IconButton icon={actionIcon} aria-label={actionLabel ?? ''} onClick={onAction} />}
    </Box>
  )
}

export interface BackHeaderProps {
  title: ReactNode
  subtitle?: ReactNode
  onBack: () => void
}

/**
 * Header with a back chevron on the inline-start (RTL: the chevron points
 * right via the `back` icon). Mirrors `.screen-header` + `.icon-btn.plain`.
 */
export function BackHeader({ title, subtitle, onBack }: BackHeaderProps) {
  return (
    <Box
      component="header"
      className="ta-screen-header ta-screen-header--back"
      sx={{ display: 'flex', alignItems: 'center', gap: 1, minHeight: 48, mb: 1.75 }}
    >
      <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={onBack} />
      <Box>
        <Typography component="h1" sx={{ m: 0, fontSize: 20, fontWeight: 800, letterSpacing: '-0.02em' }}>
          {title}
        </Typography>
        {subtitle && <Typography sx={{ mt: '1px', color: 'text.secondary', fontSize: 12 }}>{subtitle}</Typography>}
      </Box>
    </Box>
  )
}
