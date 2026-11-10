import { useEffect, useState } from 'react'
import { billingApi, type BillingMe } from '../api/billingApi'

/**
 * One shared copy of `GET /billing/me` for the whole app: the bamboo chip in
 * every header and the per-lesson prices read from it, so they always agree.
 *
 * Reads within FRESH_MS reuse it. After anything that spends or adds bamboo,
 * call `refreshBambooBalance()`: it refetches and every mounted header
 * updates in place, so the number on screen is never the one before the spend.
 */
const FRESH_MS = 60_000

let cached: { me: BillingMe; at: number } | null = null
let inFlight: Promise<BillingMe> | null = null
// Each request is numbered; an older one resolving late never overwrites a
// newer answer (a refresh fired right after a spend must win).
let seq = 0
let applied = 0
const listeners = new Set<() => void>()

function notify(): void {
  listeners.forEach((l) => l())
}

function start(): Promise<BillingMe> {
  const mine = ++seq
  const req = billingApi.getMe()
    .then((me) => {
      if (mine >= applied) {
        applied = mine
        cached = { me, at: Date.now() }
        notify()
      }
      return cached?.me ?? me
    })
    .finally(() => { if (inFlight === req) inFlight = null })
  inFlight = req
  return req
}

function fetchMe(): Promise<BillingMe> {
  if (cached && Date.now() - cached.at < FRESH_MS) return Promise.resolve(cached.me)
  return inFlight ?? start()
}

/** Refetch now (after a spend or a purchase) and update every header. */
export function refreshBambooBalance(): void {
  start().catch(() => { /* keep showing the last known balance */ })
}

/** Forget the account's numbers without refetching — for logout, where a
 *  request would only 401. Headers hide the chip until the next read. */
export function invalidateBambooBalance(): void {
  cached = null
  inFlight = null       // a request still out belongs to the old account
  applied = ++seq       // …and is dropped when it lands
  notify()
}

/** The caller's `/billing/me`, shared; `null` until known (or if it failed). */
export function useBillingMe(): BillingMe | null {
  const [me, setMe] = useState<BillingMe | null>(cached?.me ?? null)
  useEffect(() => {
    let alive = true
    const onChange = () => { if (alive) setMe(cached?.me ?? null) }
    listeners.add(onChange)
    fetchMe().then(() => { if (alive) setMe(cached?.me ?? null) }).catch(() => { /* leave it unknown */ })
    return () => { alive = false; listeners.delete(onChange) }
  }, [])
  return me
}

/**
 * The learner's bamboo balance for the app headers. `null` until known (or if
 * the read failed), so a header shows nothing rather than a wrong «۰».
 */
export function useBambooBalance(): number | null {
  const me = useBillingMe()
  return me ? (me.credits?.balance ?? 0) : null
}

/** Bamboo per use of a feature, or `null` when it is not sold for bamboo
 *  (or not known yet) — then nothing is shown rather than a guess. */
export function useBambooPrice(featureKey: string): number | null {
  const me = useBillingMe()
  const price = me?.features[featureKey]?.credit_price
  return typeof price === 'number' ? price : null
}
