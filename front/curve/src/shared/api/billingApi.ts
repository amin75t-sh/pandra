import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

/** Which distribution the app was built for. A browser build can only pay on
 *  the web; a store build pays through that store's in-app billing. */
export const APP_CHANNEL = import.meta.env.VITE_APP_CHANNEL ?? 'web'

export interface Plan {
  id: string
  key: string
  title_fa: string
  price_rials: number
  duration_days: number
  limits: Record<string, { daily: number | null; monthly: number | null }>
}

/** One feature's standing under the caller's current plan.
 *
 * `locked: true` means the feature key is absent from the plan entirely — a
 * hard wall, not a spent one. `limit: null` on an included feature means
 * unlimited use. Those are three distinct states (locked / unlimited /
 * metered-and-available) and callers must not collapse them. */
export interface FeatureState {
  locked: boolean
  label_fa: string
  daily?: { limit: number | null; used: number }
  monthly?: { limit: number | null; used: number }
}

export interface BillingMe {
  plan: { key: string | null; title_fa: string; ends_at: string | null }
  features: Record<string, FeatureState>
}

export const billingApi = {
  /** Plans purchasable on `channel` (defaults to this build's channel). */
  getPlans: (channel: string = APP_CHANNEL) =>
    apiFetch<{ plans: Plan[]; gateways: string[] }>(
      `/api/app/billing/plans?channel=${encodeURIComponent(channel)}`,
      { headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
    ),

  /** Start a purchase; the caller follows `redirect_url` to the gateway. */
  checkout: (planId: string, channel: string = APP_CHANNEL) =>
    apiFetch<{ payment_id: string; redirect_url: string }>(
      '/api/app/billing/checkout',
      {
        method: 'POST',
        headers: { Authorization: `Bearer ${getToken() ?? ''}` },
        body: JSON.stringify({ plan_id: planId, channel }),
      },
    ),

  /** The caller's plan plus per-feature quota standing. */
  getMe: () =>
    apiFetch<BillingMe>('/api/app/billing/me', {
      headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    }),
}
