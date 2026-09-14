import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { Outlet } from 'react-router-dom'
import {
  APP_INLINE_GUTTER,
  APP_MAX_WIDTH,
  BOTTOM_NAV_HEIGHT,
  BOTTOM_NAV_OFFSET,
  BOTTOM_SAFE_AREA,
} from '../theme/layout'
import { tokens } from '../theme/tokens'
import { BottomNav } from '../shared/components/BottomNav'
import type { NavKey } from '../shared/components/BottomNav'
import { useBottomNavHidden } from '../shared/hooks/useBottomNavHidden'

export interface AppLayoutProps {
  /** Which bottom-nav tab is active. Omit for the subtle variant. */
  nav?: NavKey
  /** `subtle` shows the bar without highlighting a tab (quiz). */
  subtle?: boolean
  /** `none` hides the bottom nav entirely (result screen). */
  noNav?: boolean
  /** Extra bottom padding to clear fixed composers/footers (quiz, tutor). */
  pb?: number | string
  /** Optional route content rendered instead of the router outlet. */
  children?: ReactNode
}

/**
 * Authenticated app shell — fluid across phone widths and capped at the
 * shared app-column width on larger viewports.
 */
export function AppLayout({ nav, subtle, noNav, pb }: AppLayoutProps) {
  // `?b=none` hides the nav on every route, not just `noNav` ones.
  const hostHidesNav = useBottomNavHidden()
  const showNav = !noNav && !hostHidesNav

  return (
    <Box
      sx={{
        minHeight: '100dvh',
        bgcolor: tokens.bg,
        display: 'flex',
        justifyContent: 'center',
        // Read by BOTTOM_NAV_OFFSET — lets fixed bars and route padding follow
        // whether the nav is actually showing.
        '--ta-bottom-nav-offset': showNav
          ? `calc(${BOTTOM_NAV_HEIGHT}px + ${BOTTOM_SAFE_AREA})`
          : BOTTOM_SAFE_AREA,
      }}
    >
      <Box
        sx={{
          width: '100%',
          maxWidth: APP_MAX_WIDTH,
          minHeight: '100dvh',
          position: 'relative',
          bgcolor: tokens.bg,
          '@media (min-width: 481px)': {
            borderInline: `1px solid ${tokens.border}`,
          },
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <Box
          component="main"
          className="ta-app-shell"
          sx={{
            flex: 1,
            px: APP_INLINE_GUTTER,
            pt: '20px',
            pb: pb ?? `calc(${BOTTOM_NAV_OFFSET} + 24px)`,
          }}
        >
          <Outlet />
        </Box>
        {showNav && <BottomNav active={nav} subtle={subtle} />}
      </Box>
    </Box>
  )
}
