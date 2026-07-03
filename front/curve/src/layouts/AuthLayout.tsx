import { Box } from '@mui/material'
import { Outlet } from 'react-router-dom'

/**
 * Full-viewport app shell (PWA-style): full-width on phones, a centered
 * max-width column on larger screens. Pages render via <Outlet /> and fill
 * the height, so their `flex: 1` + space-between layout keeps CTAs pinned.
 */
export function AuthLayout() {
  return (
    <Box
      sx={{
        minHeight: '100dvh',
        bgcolor: 'background.default',
        display: 'flex',
        justifyContent: 'center',
      }}
    >
      <Box
        sx={{
          width: '100%',
          maxWidth: 480,
          minHeight: '100dvh',
          bgcolor: 'background.paper',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <Outlet />
      </Box>
    </Box>
  )
}
