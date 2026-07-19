import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { Outlet } from 'react-router-dom'
import { tokens } from '../theme/tokens'
import { StatusBar } from '../shared/components/StatusBar'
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
  /** Center content max width — defaults to the design's 430px device column. */
  children?: ReactNode
}

/**
 * Authenticated app shell — the centered 430px device column the design
 * assumes. Status bar on top, scrollable content via <Outlet/>, and the
 * fixed bottom nav. Per-screen padding bottom clears the 76px nav.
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
          maxWidth: 430,
          minHeight: '100dvh',
          position: 'relative',
          bgcolor: tokens.bg,
          borderInline: `1px solid ${tokens.border}`,
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <StatusBar />
        <Box
          component="main"
          className="ta-app-shell"
          sx={{
            flex: 1,
            px: '18px',
            pt: '14px',
            pb: pb ?? (noNav ? '24px' : '104px'),
          }}
        >
          <Outlet />
        </Box>
        {!noNav && <BottomNav active={nav} subtle={subtle} />}
      </Box>
    </Box>
  )
}
