import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

export interface UserPublic {
  id: string
  phone: string
  display_name: string | null
  grade: string | null
  field: string | null
}

export interface RequestOtpResponse {
  sent: boolean
  expires_in: number
  dev_code?: string | null
}

export interface VerifyOtpResponse {
  token: string
  is_new_user: boolean
  user: UserPublic
}

/** Send a verification code to the phone (login/signup start). */
export const requestOtp = (phone: string) =>
  apiFetch<RequestOtpResponse>('/api/auth/request-otp', {
    method: 'POST',
    body: JSON.stringify({ phone }),
  })

/** Verify the code; returns a token + whether this created a new account. */
export const verifyOtp = (phone: string, code: string) =>
  apiFetch<VerifyOtpResponse>('/api/auth/verify-otp', {
    method: 'POST',
    body: JSON.stringify({ phone, code }),
  })

/** Current user for the stored bearer token. */
export const fetchMe = () =>
  apiFetch<UserPublic>('/api/auth/me', {
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })
