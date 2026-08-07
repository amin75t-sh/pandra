import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import type { IconName } from '../icons/AppIcon'
import { AppIcon } from '../icons/AppIcon'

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

/** A round icon button in the dark header's own white-on-dark idiom. */
function HeaderIconButton({ icon, label, onClick }: { icon: IconName; label: string; onClick?: () => void }) {
  return (
    <Box
      component="button"
      type="button"
      aria-label={label}
      onClick={onClick}
      sx={{
        flex: 'none',
        width: 36, height: 36,
        display: 'grid', placeItems: 'center',
        borderRadius: '12px',
        border: 0,
        backgroundColor: 'rgba(255,255,255,0.12)',
        color: '#ffffff',
        cursor: 'pointer',
        '&:active': { backgroundColor: 'rgba(255,255,255,0.2)' },
      }}
    >
      <AppIcon name={icon} sx={{ '& svg': { width: 16, height: 16 } }} />
    </Box>
  )
}

/**
 * Standard screen header — dark-primary rounded bar (mirrors Home's hero
 * header): title/subtitle on the inline-start in white, optional trailing
 * icon button on the inline-end.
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
        gap: '10px',
        borderRadius: `${tokens.radiusLg}px`,
        backgroundColor: tokens.primary1,
        px: '14px',
        py: '12px',
        mb: compact ? 1 : 1.75,
      }}
    >
      {leading ?? (
        <Box sx={{ minWidth: 0 }}>
          <Typography component="h1" className="ta-header-title" sx={{ m: 0, fontSize: 17, fontWeight: 800, letterSpacing: '-0.02em', color: '#ffffff' }}>
            {title}
          </Typography>
          {subtitle && (
            <Typography className="ta-header-subtitle" sx={{ mt: '2px', color: 'rgba(255,255,255,0.72)', fontSize: 11.5 }}>
              {subtitle}
            </Typography>
          )}
        </Box>
      )}
      {actionIcon && <HeaderIconButton icon={actionIcon} label={actionLabel ?? ''} onClick={onAction} />}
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
 * right via the `back` icon). Same dark-primary bar as `AppHeader`.
 */
export function BackHeader({ title, subtitle, onBack }: BackHeaderProps) {
  return (
    <Box
      component="header"
      className="ta-screen-header ta-screen-header--back"
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: '10px',
        borderRadius: `${tokens.radiusLg}px`,
        backgroundColor: tokens.primary1,
        px: '14px',
        py: '12px',
        mb: 1.75,
      }}
    >
      <HeaderIconButton icon="back" label="بازگشت" onClick={onBack} />
      <Box sx={{ minWidth: 0 }}>
        <Typography component="h1" sx={{ m: 0, fontSize: 17, fontWeight: 800, letterSpacing: '-0.02em', color: '#ffffff' }}>
          {title}
        </Typography>
        {subtitle && <Typography sx={{ mt: '2px', color: 'rgba(255,255,255,0.72)', fontSize: 11.5 }}>{subtitle}</Typography>}
      </Box>
    </Box>
  )
}
