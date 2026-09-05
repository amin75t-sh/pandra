import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { APP_INLINE_GUTTER } from '../../theme/layout'
import type { IconName } from '../icons/AppIcon'
import { AppIcon } from '../icons/AppIcon'
import pandaAvatar from '../../assets/mascot/panda-avatar.webp'
import pandaCoin from '../../assets/panda-coin.png'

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
        width: 32, height: 32,
        display: 'grid', placeItems: 'center',
        borderRadius: '10px',
        border: 0,
        backgroundColor: 'transparent',
        color: tokens.accentOn,
        cursor: 'pointer',
        '&:active': { backgroundColor: 'rgba(255,255,255,0.12)' },
      }}
    >
      <AppIcon name={icon} sx={{ '& svg': { width: 20, height: 20 } }} />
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
  const nav = useNavigate()

  return (
    <Box
      component="header"
      className="ta-screen-header"
      sx={{
        display: 'grid',
        gridTemplateColumns: '96px minmax(0, 1fr) 96px',
        alignItems: 'center',
        gap: '4px',
        height: 60,
        // Sticky (not fixed): keeps its normal-flow slot — including the
        // negative margins that bleed it to the column's edges — and only
        // clamps to the viewport top once scrolled past. Mirrors HomeHeader.
        position: 'sticky',
        top: 0,
        zIndex: 10,
        mx: `calc(-1 * ${APP_INLINE_GUTTER})`,
        mt: '-20px',
        borderEndStartRadius: `${tokens.radiusXs}px`,
        borderEndEndRadius: `${tokens.radiusXs}px`,
        backgroundColor: tokens.primary2,
        px: APP_INLINE_GUTTER,
        mb: compact ? '12px' : '16px',
      }}
    >
      <Box
        component="button"
        type="button"
        onClick={() => nav('/app/tutor')}
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: '2px',
          height: 40,
          width: 89,
          px: '1.5px',
          border: '1px solid white',
          borderRadius: '8px',
          bgcolor: 'transparent',
          color: tokens.accentOn,
          fontFamily: 'inherit',
          cursor: 'pointer',
          '&:active': { bgcolor: 'rgba(255,255,255,0.12)' },
        }}
      >
        <Box component="img" src={pandaAvatar} alt="" sx={{ width: 24, height: 24, objectFit: 'contain' }} />
        <Typography component="span" sx={{ fontSize: 13, fontWeight: 500 }}>
          پاندرابات
        </Typography>
      </Box>

      {leading ?? (
        <Box sx={{ minWidth: 0, textAlign: 'center' }}>
          <Typography component="h1" className="ta-header-title" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.accentOn, whiteSpace: 'nowrap' }}>
            {title}
          </Typography>
          {subtitle && (
            <Typography className="ta-header-subtitle" sx={{ mt: '2px', color: 'rgba(255,255,255,0.72)', fontSize: 10.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {subtitle}
            </Typography>
          )}
        </Box>
      )}

      <Box dir="ltr" sx={{ display: 'flex', alignItems: 'center', gap: '8px', justifyContent: 'flex-start' }}>
        <HeaderIconButton icon="bell" label="اعلان‌ها" onClick={() => nav('/notifications')} />
        {actionIcon ? (
          <HeaderIconButton icon={actionIcon} label={actionLabel ?? ''} onClick={onAction} />
        ) : (
          <Box component="img" src={pandaCoin} alt="سکه‌های پاندرابات" sx={{ width: 22, height: 22, borderRadius: '50%', objectFit: 'cover', flex: 'none' }} />
        )}
      </Box>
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
        display: 'grid',
        gridTemplateColumns: '40px 1fr 40px',
        alignItems: 'center',
        minHeight: 60,
        py: '8px',
        boxSizing: 'border-box',
        // Sticky (not fixed): see AppHeader above for why.
        position: 'sticky',
        top: 0,
        zIndex: 10,
        mx: `calc(-1 * ${APP_INLINE_GUTTER})`,
        mt: '-20px',
        mb: '16px',
        px: '12px',
        borderEndStartRadius: `${tokens.radiusXs}px`,
        borderEndEndRadius: `${tokens.radiusXs}px`,
        backgroundColor: tokens.primary2,
      }}
    >
      <HeaderIconButton icon="back" label="بازگشت" onClick={onBack} />
      <Box sx={{ minWidth: 0, textAlign: 'center' }}>
        <Typography
          component="h1"
          sx={{
            m: 0,
            fontSize: 14,
            fontWeight: 800,
            lineHeight: 1.45,
            color: tokens.accentOn,
            display: '-webkit-box',
            WebkitBoxOrient: 'vertical',
            WebkitLineClamp: 2,
            overflow: 'hidden',
            overflowWrap: 'anywhere',
          }}
        >
          {title}
        </Typography>
        {subtitle && (
          <Typography sx={{ mt: '2px', color: 'rgba(255,255,255,0.72)', fontSize: 10, lineHeight: 1.4, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {subtitle}
          </Typography>
        )}
      </Box>
      <Box />
    </Box>
  )
}
