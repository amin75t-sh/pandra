import { useEffect, useState } from 'react'
import { billingApi } from '../api/billingApi'
import { dispatchPaymentRequired } from '../api/client'

/**
 * Whether a feature is outside the learner's plan, read once from
 * `GET /billing/me`. `null` while unknown (or if the read failed), so a screen
 * never locks something on a guess; the server's 402 stays the real gate.
 */
export function useFeatureLocked(featureKey: string): boolean | null {
  const [locked, setLocked] = useState<boolean | null>(null)
  useEffect(() => {
    let cancelled = false
    billingApi.getMe()
      .then((me) => { if (!cancelled) setLocked(Boolean(me.features[featureKey]?.locked)) })
      .catch(() => { /* unknown: leave unlocked-looking, the server still gates */ })
    return () => { cancelled = true }
  }, [featureKey])
  return locked
}

/** Open the upgrade sheet for a feature the plan doesn't include — the same
 * sheet a 402 opens, so the learner meets the wall before doing any work. */
export function openPlanRequired(featureKey: string, message: string): void {
  dispatchPaymentRequired({ code: 'PLAN_REQUIRED', message, details: { feature: featureKey } })
}
