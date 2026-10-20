/**
 * Student-to-student referral API (paid in bamboo).
 *
 * `GET /api/referral` is flat — no nested stats object. `label` is a display
 * name or a masked phone like `0912•••45` (Latin digits; the UI converts).
 */
import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

export type ReferralStatus = 'pending' | 'activated' | 'subscribed'

export interface ReferralInvitee {
  label: string
  status: ReferralStatus
  bamboo: number
  created_at: string
}

export interface ReferralSummary {
  code: string
  link: string
  invited: number
  activated: number
  bamboo_earned: number
  monthly_cap: number
  monthly_used: number
  invitees: ReferralInvitee[]
}

const authHeader = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken() ?? ''}`,
})

export const getReferral = () =>
  apiFetch<ReferralSummary>('/api/referral', { headers: authHeader() })

/** Throws ApiError with code REFERRAL_INVALID | REFERRAL_SELF | REFERRAL_NOT_ELIGIBLE. */
export const checkReferral = (code: string) =>
  apiFetch<{ valid: true }>(`/api/referral/check?code=${encodeURIComponent(code)}`, {
    headers: authHeader(),
  })

/** Same errors as `checkReferral`; claiming the same code twice is a no-op success. */
export const claimReferral = (code: string) =>
  apiFetch<{ claimed: true }>('/api/referral/claim', {
    method: 'POST',
    body: JSON.stringify({ code }),
    headers: authHeader(),
  })
