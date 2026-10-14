import { useEffect, useState } from 'react'
import { billingApi } from '../api/billingApi'

/** Reuse one `GET /billing/me` across headers for this long. */
const FRESH_MS = 60_000

let cached: { balance: number; at: number } | null = null
let inFlight: Promise<number> | null = null

function fetchBalance(): Promise<number> {
  if (cached && Date.now() - cached.at < FRESH_MS) return Promise.resolve(cached.balance)
  inFlight ??= billingApi.getMe()
    .then((me) => {
      const balance = me.credits?.balance ?? 0
      cached = { balance, at: Date.now() }
      return balance
    })
    .finally(() => { inFlight = null })
  return inFlight
}

/** Forget the cached balance (after a purchase), so the next header reads it fresh. */
export function invalidateBambooBalance(): void {
  cached = null
}

/**
 * The learner's bamboo balance for the app headers. `null` until known (or if
 * the read failed), so a header shows nothing rather than a wrong «۰».
 */
export function useBambooBalance(): number | null {
  const [balance, setBalance] = useState<number | null>(cached?.balance ?? null)
  useEffect(() => {
    let cancelled = false
    fetchBalance()
      .then((b) => { if (!cancelled) setBalance(b) })
      .catch(() => { /* leave it unknown */ })
    return () => { cancelled = true }
  }, [])
  return balance
}
