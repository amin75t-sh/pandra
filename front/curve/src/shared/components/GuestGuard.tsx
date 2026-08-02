import { Box, CircularProgress } from '@mui/material'
import { Navigate, Outlet } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'

/** Keeps an already-resolved authenticated user out of the login flow. */
export function GuestGuard() {
  const { user, hydrating } = useAuth()

  if (hydrating) {
    return (
      <Box sx={{ minHeight: '100dvh', display: 'grid', placeItems: 'center' }}>
        <CircularProgress size={28} />
      </Box>
    )
  }

  if (user) {
    return <Navigate to={user.is_complete ? '/app/home' : '/complete-profile'} replace />
  }

  return <Outlet />
}
