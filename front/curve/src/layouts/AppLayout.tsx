import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { Outlet } from 'react-router-dom'
import { tokens } from '../theme/tokens'
import { BottomNav } from '../shared/components/BottomNav'
import type { NavKey } from '../shared/components/BottomNav'

export interface AppLayoutProps {
  /** Which bottom-nav tab is active. Omit for the subtle variant. */
  nav?: NavKey
  /** `subtle` shows the bar without highlighting a tab (quiz). */
  subtle?: boolean
  /** `none` hides the bottom nav entirely (result screen). */
  noNav?: boolean
  /** Extra bottom padding to clear fixed composers/footers (quiz, tutor). */
  pb?: number | string
  /** Center content max width — the Figma mobile canvas is 360px. */
  children?: ReactNode
}

/**
 * Authenticated app shell — the centered 430px device column the design
 * assumes. Scrollable content via <Outlet/> and the fixed bottom nav.
 * Per-screen padding bottom clears the 76px nav.
 */
export function AppLayout({ nav, subtle, noNav, pb }: AppLayoutProps) {
  return (
    <Box
      sx={{
        minHeight: '100dvh',
        bgcolor: tokens.bg,
        display: 'flex',
        justifyContent: 'center',
      }}
    >
      <Box
        sx={{
          width: '100%',
          maxWidth: 360,
          minHeight: '100dvh',
          position: 'relative',
          bgcolor: tokens.bg,
          borderInline: `1px solid ${tokens.border}`,
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <Box
          component="main"
          className="ta-app-shell"
          sx={{
            flex: 1,
            px: '16px',
            pt: '20px',
            // The nav is 64px and sits flush on the bottom edge (Figma 47:797),
            // so 88px clears it with a comfortable margin. It was 104px when the
            // bar was 76px tall and floated 10px off the edge.
            pb: pb ?? (noNav ? '24px' : '88px'),
          }}
        >
          <Outlet />
        </Box>
        {!noNav && <BottomNav active={nav} subtle={subtle} />}
      </Box>
    </Box>
  )
}
