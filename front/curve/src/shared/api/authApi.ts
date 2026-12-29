import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

export interface UserPublic {
  id: string
  phone: string
  display_name: string | null
  grade: string | null
  field: string | null
  is_complete: boolean
  /** ISO timestamp of account creation. */
  created_at: string | null
}

export interface UpdateMeInput {
  display_name: string
  grade: string
  /** null for primary learners (grades 3–6, no رشته). */
  field: string | null
}

export interface GradeChoice {
  grade: number
  label: string
  state: 'available' | 'interest' | 'retry'
  requires_field: boolean
}

export const registerGradeInterest = (grade: number) =>
  apiFetch<{ registered: true }>('/api/auth/grade-interest', {
    method: 'POST', headers: { Authorization: 'Bearer ' + getToken() },
    body: JSON.stringify({ grade }),
  })

export interface Capabilities {
  grades?: GradeChoice[]
  primary_grades: string[]
  primary_active: boolean
  primary_learning: boolean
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
export const verifyOtp = (phone: string, code: string, visit_token?: string) =>
  apiFetch<VerifyOtpResponse>('/api/auth/verify-otp', {
    method: 'POST',
    body: JSON.stringify({ phone, code, visit_token }),
  })

/** Current user for the stored bearer token. */
export const fetchMe = () =>
  apiFetch<UserPublic>('/api/auth/me', {
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })

/** Save the required learner identity fields and return the refreshed user. */
export const updateMe = (profile: UpdateMeInput) =>
  apiFetch<UserPublic>('/api/auth/me', {
    method: 'PATCH',
    body: JSON.stringify(profile),
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })

/** Server-authoritative Primary V2 capabilities for the current learner. */
export const fetchCapabilities = () =>
  apiFetch<Capabilities>('/api/auth/capabilities', {
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })
