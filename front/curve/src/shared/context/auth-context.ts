import { createContext } from 'react'
import type { UserPublic, VerifyOtpResponse } from '../api/authApi'

export interface AuthState {
  /** phone entered on the Phone screen, carried to the OTP screen */
  phone: string
  setPhone: (p: string) => void
  token: string | null
  user: UserPublic | null
  setUser: (u: UserPublic | null) => void
  /** persist a successful verify-otp result */
  saveSession: (r: VerifyOtpResponse) => void
  logout: () => void
}

export const AuthContext = createContext<AuthState | null>(null)
