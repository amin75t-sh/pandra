import { Box } from '@mui/material'
import type { SxProps } from '@mui/material'
import type { Theme } from '@mui/material/styles'
import { tokens } from '../../theme/tokens'
import { cn } from '../../utils/cn'
import type { IconName } from '../icons/AppIcon'
import { AppIcon } from '../icons/AppIcon'

export interface IconButtonProps {
  icon: IconName
  /** Accessible label (Persian). */
  'aria-label': string
  onClick?: () => void
  /** `plain` removes the border/background (back chevrons, transparent actions). */
  variant?: 'default' | 'plain'
  sx?: SxProps<Theme>
}

const SIZE = 21

/**
 * Square outline icon button — the design's `.icon-btn`. Flat: a 1px border
 * on a near-white surface, 16px radius, 48px tap target. The `plain` variant
 * strips chrome for inline back chevrons and transparent actions.
 */
export function IconButton({ icon, variant = 'default', onClick, sx, ...aria }: IconButtonProps) {
  const plain = variant === 'plain'
  return (
    <Box
      component="button"
      type="button"
      onClick={onClick}
      className={cn('ta-icon-btn', `ta-icon-btn--${variant}`)}
      aria-label={aria['aria-label']}
      sx={{
        width: tokens.tap,
        height: tokens.tap,
        display: 'grid',
        placeItems: 'center',
        cursor: 'pointer',
        borderRadius: '16px',
        border: plain ? '1px solid transparent' : `1px solid ${tokens.border}`,
        backgroundColor: plain ? 'transparent' : 'rgba(255,255,255,0.86)',
        boxShadow: 'none',
        color: 'inherit',
        '&:active': { transform: 'scale(0.97)' },
        ...sx,
      }}
    >
      <AppIcon name={icon} sx={{ '& svg': { width: SIZE, height: SIZE } }} />
    </Box>
  )
}
