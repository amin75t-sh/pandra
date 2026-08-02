import { createContext } from 'react'
import type { UserPublic, VerifyOtpResponse } from '../api/authApi'

export interface AuthState {
  /** phone entered on the Phone screen, carried to the OTP screen */
  phone: string
  setPhone: (p: string) => void
  token: string | null
  user: UserPublic | null
  setUser: (u: UserPublic | null) => void
  /**
   * True until the stored token has been checked against the backend. Guards
   * must wait for this, otherwise a page refresh briefly looks logged-out and
   * bounces the user to /phone.
   */
  hydrating: boolean
  /** persist a successful verify-otp result */
  saveSession: (r: VerifyOtpResponse) => void
  logout: () => void
}

export const AuthContext = createContext<AuthState | null>(null)
