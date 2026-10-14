import { Box } from '@mui/material'
import { PageSkeleton } from './Skeletons'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'

/**
 * Route guard for the authenticated app.
 *
 * Renders nothing decisive until the stored token has been checked
 * (`hydrating`), so a page refresh doesn't flash the login screen. An
 * unauthenticated visitor is sent to /phone with the attempted path in
 * location state, so the OTP flow can return them where they were headed.
 */
export function AuthGuard() {
  const { token, user, hydrating } = useAuth()
  const loc = useLocation()

  if (hydrating) {
    return (
      <Box aria-busy="true" sx={{ minHeight: '100dvh', p: '20px 16px' }}>
        <PageSkeleton />
      </Box>
    )
  }

  if (!token) {
    return <Navigate to="/phone" replace state={{ from: loc.pathname + loc.search }} />
  }

  if (user && !user.is_complete) {
    return <Navigate to="/complete-profile" replace />
  }

  return <Outlet />
}
