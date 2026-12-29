import { bindVisit, restartVisit } from '../entry/visit'
import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import type { UserPublic } from '../api/authApi'
import { fetchMe } from '../api/authApi'
import { UNAUTHORIZED_EVENT } from '../api/client'
import {
  saveToken, getToken, clearToken,
  getPendingPhone, savePendingPhone, clearPendingPhone,
} from '../../utils/storage'
import { AuthContext, type AuthState } from './auth-context'
import { claimThisDevice, unlinkThisDevice } from '../push/deviceLink'
import { invalidateBambooBalance } from '../hooks/useBambooBalance'
import { clearPrimaryCaches } from '../primary'

/** Holds auth state (phone in-flight, token, user) for the onboarding flow. */
export function AuthProvider({ children }: { children: ReactNode }) {
  // Seeded from sessionStorage so a refresh on the OTP screen keeps the number.
  const [phone, setPhoneState] = useState(getPendingPhone)
  const [token, setToken] = useState<string | null>(getToken())
  const [user, setUser] = useState<UserPublic | null>(null)
  const [hydrating, setHydrating] = useState<boolean>(() => Boolean(getToken()))

  const setPhone = useCallback((p: string) => {
    setPhoneState(p)
    savePendingPhone(p)
  }, [])

  const clearSession = useCallback(() => {
    // Logout/expiry: old private drafts, last-chat id and subject caches must
    // never be readable by the next account on this device.
    clearPrimaryCaches()
    clearToken()
    // The header's cached balance belongs to the account that just left.
    invalidateBambooBalance()
    clearPendingPhone()
    setToken(null)
    setUser(null)
    setPhoneState('')
  }, [])

  // A deliberate logout also releases this phone's pushes. The 401 path below
  // does not: its token is already dead, so the call could only fail — and
  // whoever logs in next claims the phone anyway.
  const logout = useCallback(() => {
    unlinkThisDevice(getToken())
    restartVisit()
    window.dispatchEvent(new Event('entry:logout'))
    clearSession()
  }, [clearSession])

  // Inside the Android app, bind this phone's push notifications to the
  // session as soon as there is one. A no-op in a browser tab.
  useEffect(() => {
    if (token && user?.id) {
      void claimThisDevice()
      bindVisit(token)
    }
  }, [token, user?.id])

  // Validate a stored token once on boot. An expired token is cleared here, so
  // the guard sees the truth rather than trusting whatever is in localStorage.
  useEffect(() => {
    if (!token || !hydrating) {
      setHydrating(false)
      return
    }
    let cancelled = false
    fetchMe()
      .then((u) => {
        if (!cancelled) setUser(u)
      })
      .catch(() => {
        // 401 already fires UNAUTHORIZED_EVENT below; anything else (offline,
        // backend down) must NOT log the user out — keep the token and let the
        // individual screens surface their own errors.
      })
      .finally(() => {
        if (!cancelled) setHydrating(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, hydrating])

  // One place handles an expired/invalid token for the whole app.
  useEffect(() => {
    const onUnauthorized = () => {
      if (getToken()) restartVisit()
      clearSession()
    }
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [clearSession])

  const value = useMemo<AuthState>(
    () => ({
      phone,
      setPhone,
      token,
      user,
      setUser,
      hydrating,
      saveSession: (r) => {
        // Any pre-existing session token means a different/previous account
        // session may have left private drafts/history; clear before binding
        // the new identity. A fresh first login has no previous token.
        const hadPreviousSession = Boolean(getToken())
        if (hadPreviousSession || (user?.id && r.user?.id && user.id !== r.user.id)) {
          clearPrimaryCaches()
        }
        saveToken(r.token)
        clearPendingPhone()   // verification finished; the number is no longer in flight
        setToken(r.token)
        setUser(r.user)
        setHydrating(false)
      },
      logout,
    }),
    [phone, setPhone, token, user, hydrating, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
