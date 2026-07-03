import { useContext } from 'react'
import { AuthContext, type AuthState } from '../context/auth-context'

/** Access auth state; throws if used outside <AuthProvider>. */
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within <AuthProvider>')
  return ctx
}
