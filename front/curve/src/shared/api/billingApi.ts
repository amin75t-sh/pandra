import { apiFetch } from './client'
import { getStoreChannel, getToken } from '../../utils/storage'
import { inAppHost } from '../hooks/useInAppHost'

/** Channels whose checkout answers with a link into the native app's store
 *  purchase screen rather than a web gateway. */
const STORE_CHANNELS = new Set(['bazaar', 'myket'])

/**
 * Where this session pays. Inside the Android app it is the store the app
 * came from (`?store=` on its start URL, remembered), Cafe Bazaar by default —
 * the store forbids selling from its app through any other route, and one
 * bundle serves both the browser and the app, so this cannot be a build-time
 * value.
 * Everywhere else it is the build's channel, `web` unless overridden.
 *
 * A function, evaluated per call: this module loads before `main.tsx` has
 * recorded the app's launch marker, so a module-level constant would read
 * the marker from the previous session (or none, on a first launch).
 */
export function billingChannel(): string {
  return inAppHost() ? (getStoreChannel() ?? 'bazaar') : (import.meta.env.VITE_APP_CHANNEL ?? 'web')
}

export function isStoreChannel(channel: string): boolean {
  return STORE_CHANNELS.has(channel)
}

export interface Plan {
  id: string
  key: string
  title_fa: string
  price_rials: number
  duration_days: number
  limits: Record<string, { daily: number | null; monthly: number | null }>
  /** Bamboo granted per purchased period; `null` for a plan that grants none. */
  period_credits?: number | null
  is_featured?: boolean
}

/** A bamboo pack (pay-as-you-go credits). Store channels list only the
 *  packs that have a SKU for that store. */
export interface CreditPack {
  id: string
  key: string
  title_fa: string
  credits: number
  price_rials: number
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
  /** Bamboo per use; `null` when not sold for bamboo. A bamboo plan
   *  (subscription or free) pays every use with it; only a legacy quota
   *  subscription, which never spends bamboo, always gets `null`. */
  credit_price?: number | null
}

export interface BillingMe {
  plan: {
    key: string | null
    title_fa: string
    ends_at: string | null
    period_credits?: number | null
    /** The free plan's next monthly bamboo top-up (naive UTC ISO). */
    next_top_up_at?: string | null
  }
  features: Record<string, FeatureState>
  credits?: {
    balance: number
    /** Bamboo from the active plan, which expires with it. */
    plan?: { amount: number; expires_at: string } | null
    free?: number
    purchased?: number
  }
  /** Real ledger facts from the free-credit policy v2 (welcome gift + the
   *  current Jalali month's grant). The UI shows messages only when these say
   *  a grant was actually recorded. */
  free_credit?: {
    policy_version: string
    policy_enabled: boolean
    monthly_credits: number
    welcome: { granted: boolean; amount: number; seen?: boolean }
    monthly: { granted: boolean; amount: number; ref: string | null; month: string }
  }
}

/** A store-app discount code checked against one plan or bamboo pack. */
export interface DiscountValidation {
  valid: boolean
  code: string
  discount_rials: number
  final_price_rials: number
  message: string | null
}

export const billingApi = {
  /** Plans purchasable on `channel` (defaults to this session's channel).
   *  `dynamic_discount` is true only where a code can actually be honoured
   *  (Bazaar, with the feature configured), so the client can hide the field
   *  everywhere else. Optional so an older backend response still types. */
  getPlans: (channel: string = billingChannel()) =>
    apiFetch<{
      plans: Plan[]
      credit_packs?: CreditPack[]
      gateways: string[]
      dynamic_discount?: boolean
    }>(
      `/api/app/billing/plans?channel=${encodeURIComponent(channel)}`,
      { headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
    ),

  /** Preview a discount code against one purchasable item. A refusal the
   *  learner can act on answers `valid: false` with a `message`, not an error. */
  validateDiscount: (
    code: string,
    item: { planId?: string; packId?: string },
    channel: string = billingChannel(),
  ) => {
    const body: { code: string; channel: string; plan_id?: string; credit_pack_id?: string } = {
      code,
      channel,
    }
    if (item.planId) body.plan_id = item.planId
    if (item.packId) body.credit_pack_id = item.packId
    return apiFetch<DiscountValidation>('/api/app/billing/discount/validate', {
      method: 'POST',
      headers: { Authorization: `Bearer ${getToken() ?? ''}` },
      body: JSON.stringify(body),
    })
  },

  /** Start a purchase. `redirect_url` is the web gateway, or on a store
   *  channel the `pandra://purchase` link that opens the app's store screen.
   *  `code` is sent only when non-empty — never as `null`. */
  checkout: (planId: string, channel: string = billingChannel(), code?: string) => {
    const body: { plan_id: string; channel: string; discount_code?: string } = {
      plan_id: planId,
      channel,
    }
    if (code) body.discount_code = code
    return apiFetch<{ payment_id: string; redirect_url: string }>(
      '/api/app/billing/checkout',
      {
        method: 'POST',
        headers: { Authorization: `Bearer ${getToken() ?? ''}` },
        body: JSON.stringify(body),
      },
    )
  },

  /** Start a bamboo purchase: a redirect gateway on the web, or — in the
   *  Android app (Myket/Bazaar) — a `pandra://purchase` link to the store.
   *  `code` is sent only when non-empty — never as `null`. */
  checkoutPack: (packId: string, channel: string = billingChannel(), code?: string) => {
    const body: { credit_pack_id: string; channel: string; discount_code?: string } = {
      credit_pack_id: packId,
      channel,
    }
    if (code) body.discount_code = code
    return apiFetch<{ payment_id: string; redirect_url: string }>(
      '/api/app/billing/checkout',
      {
        method: 'POST',
        headers: { Authorization: `Bearer ${getToken() ?? ''}` },
        body: JSON.stringify(body),
      },
    )
  },

  /** The caller's plan plus per-feature quota standing. */
  getMe: () =>
    apiFetch<BillingMe>('/api/app/billing/me', {
      headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    }),
}
