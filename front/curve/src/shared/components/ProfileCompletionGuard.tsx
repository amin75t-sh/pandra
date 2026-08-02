import { Box, CircularProgress } from '@mui/material'
import { Navigate, Outlet } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'

/** Allows only authenticated users whose required profile fields are missing. */
export function ProfileCompletionGuard() {
  const { token, user, hydrating } = useAuth()

  if (hydrating) {
    return (
      <Box sx={{ minHeight: '100dvh', display: 'grid', placeItems: 'center' }}>
        <CircularProgress size={28} />
      </Box>
    )
  }

  if (!token) return <Navigate to="/phone" replace />
  if (!user) return <Navigate to="/app/home" replace />
  if (user.is_complete) return <Navigate to="/app/home" replace />

  return <Outlet />
}
