import { useCallback, useEffect, useRef, useState } from 'react'
import { billingApi, isStoreChannel } from '../api/billingApi'
import type { BillingMe, CreditPack, Plan } from '../api/billingApi'
import { errorMessage } from '../api/client'
import { useToast } from '../components/Toast'

/** A store purchase handed to the app, waiting for the learner to come back. */
export interface StorePurchase {
  planId: string
  planKey: string
  /** `pandra://purchase?sku=…&order=…`, from checkout. */
  link: string
  /** The caller's plan when the purchase started, to tell a new credit from
   *  a subscription that was already there. */
  before: BillingMe['plan']
}

/** How long after returning to give the app's verify call a second chance. */
const RECHECK_MS = 2000

function credited(purchase: StorePurchase, now: BillingMe['plan']): boolean {
  if (now.key !== purchase.planKey) return false
  return purchase.before.key !== purchase.planKey || now.ends_at !== purchase.before.ends_at
}

export interface PlanPurchase {
  /** The plan whose checkout is in flight. */
  buyingId: string | null
  /** On a store channel, the purchase waiting on its second tap. */
  pending: StorePurchase | null
  buy: (plan: Plan) => Promise<void>
  /** Buy a bamboo pack: web gateway only in phase 1 (no pack reaches a store
   *  channel), so this is always a redirect. */
  buyPack: (pack: CreditPack) => Promise<void>
  /** Drop a pending store purchase — its link carries one plan's SKU and
   *  order, so it must not survive the learner picking another plan. */
  reset: () => void
}

/**
 * Buying a plan, shared by the plans screen and the paywall sheet.
 *
 * On the web the checkout's `redirect_url` is the gateway and the page simply
 * goes there. Inside the Android app the purchase is Cafe Bazaar's, made by
 * the app's native purchase screen, so buying takes two taps: `buy` asks the
 * server for an order and leaves it in `pending`, whose `link` the caller
 * renders as a real anchor for the second tap. It has to be an anchor —
 * Chrome only hands a custom scheme to the app on a user gesture, and the
 * gesture from the first tap has lapsed by the time checkout answers.
 *
 * The app verifies the purchase with the server before it closes, so coming
 * back to the page is the cue to look at the plan again: `onCredited` if it
 * changed, otherwise the pending purchase is quietly dropped. A cancel in
 * Bazaar and a verify the app is still retrying look the same from here, and
 * neither is a failed payment, so neither says so.
 */
export function usePlanPurchase(
  channel: string,
  onCredited: (plan: BillingMe['plan']) => void,
): PlanPurchase {
  const toast = useToast()
  const store = isStoreChannel(channel)
  const [buyingId, setBuyingId] = useState<string | null>(null)
  const [pending, setPending] = useState<StorePurchase | null>(null)
  // Callers pass an inline callback; a ref keeps the listener below from
  // being re-attached on every render.
  const onCreditedRef = useRef(onCredited)
  useEffect(() => {
    onCreditedRef.current = onCredited
  })

  const buy = useCallback(
    async (plan: Plan) => {
      if (buyingId) return
      setBuyingId(plan.id)
      try {
        if (store) {
          const [{ redirect_url }, me] = await Promise.all([
            billingApi.checkout(plan.id, channel),
            billingApi.getMe(),
          ])
          setPending({ planId: plan.id, planKey: plan.key, link: redirect_url, before: me.plan })
          setBuyingId(null)
        } else {
          const { redirect_url } = await billingApi.checkout(plan.id, channel)
          window.location.href = redirect_url
        }
      } catch (e) {
        toast.show(errorMessage(e, 'شروع خرید ناموفق بود.'))
        setBuyingId(null)
      }
    },
    [buyingId, store, channel, toast],
  )

  const buyPack = useCallback(
    async (pack: CreditPack) => {
      if (buyingId) return
      setBuyingId(pack.id)
      try {
        const { redirect_url } = await billingApi.checkoutPack(pack.id, channel)
        window.location.href = redirect_url
      } catch (e) {
        toast.show(errorMessage(e, 'شروع خرید ناموفق بود.'))
        setBuyingId(null)
      }
    },
    [buyingId, channel, toast],
  )

  const reset = useCallback(() => setPending(null), [])

  useEffect(() => {
    if (!pending) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    async function check(retry: boolean) {
      try {
        const me = await billingApi.getMe()
        if (cancelled) return
        if (credited(pending!, me.plan)) {
          setPending(null)
          onCreditedRef.current(me.plan)
          return
        }
      } catch {
        if (cancelled) return
      }
      if (retry) timer = setTimeout(() => void check(false), RECHECK_MS)
      else setPending(null)
    }

    function onVisible() {
      if (document.visibilityState !== 'visible') return
      clearTimeout(timer)
      void check(true)
    }

    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [pending])

  return { buyingId, pending, buy, buyPack, reset }
}
