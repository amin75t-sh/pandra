import { useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import type { UserPublic } from '../api/authApi'
import { saveToken, getToken, clearToken } from '../../utils/storage'
import { AuthContext, type AuthState } from './auth-context'

/** Holds auth state (phone in-flight, token, user) for the onboarding flow. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [phone, setPhone] = useState('')
  const [token, setToken] = useState<string | null>(getToken())
  const [user, setUser] = useState<UserPublic | null>(null)

  const value = useMemo<AuthState>(
    () => ({
      phone,
      setPhone,
      token,
      user,
      setUser,
      saveSession: (r) => {
        saveToken(r.token)
        setToken(r.token)
        setUser(r.user)
      },
      logout: () => {
        clearToken()
        setToken(null)
        setUser(null)
        setPhone('')
      },
    }),
    [phone, token, user],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
