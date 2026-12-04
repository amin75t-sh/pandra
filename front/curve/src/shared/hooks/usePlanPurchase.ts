import { useCallback, useEffect, useRef, useState } from 'react'
import { billingApi, isStoreChannel } from '../api/billingApi'
import type { BillingMe, CreditPack, Plan } from '../api/billingApi'
import { errorMessage } from '../api/client'
import { useToast } from '../components/Toast'
import { bambooArrived } from '../api/billingMappers'

/** A store purchase handed to the app, waiting for the learner to come back. */
export interface StorePurchase {
  /** The plan's or pack's id; the paywall shows the link only for it. */
  itemId: string
  /** `pandra://purchase?sku=…&order=…`, from checkout. */
  link: string
  /** Whether `GET /me` now shows this purchase landed. */
  landed: (me: BillingMe) => boolean
  /** Called with that `GET /me` when it has. */
  onLanded: (me: BillingMe) => void
}

/** How long after returning to give the app's verify call a second chance. */
const RECHECK_MS = 2000

function planLanded(planKey: string, before: BillingMe['plan']) {
  return (me: BillingMe) =>
    me.plan.key === planKey && (before.key !== planKey || me.plan.ends_at !== before.ends_at)
}

export interface PlanPurchase {
  /** The plan whose checkout is in flight. */
  buyingId: string | null
  /** On a store channel, the purchase waiting on its second tap. */
  pending: StorePurchase | null
  /** `discountCode` is the code the learner applied in the paywall, already
   *  validated against this plan; it is sent only when present. */
  buy: (plan: Plan, discountCode?: string) => Promise<void>
  /** Buy a bamboo pack: two taps in a store, like a plan; a redirect on the web. */
  buyPack: (pack: CreditPack, discountCode?: string) => Promise<void>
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
 * neither is a failed payment, so neither says so. A bamboo pack is spotted
 * by the balance growing.
 */
export function usePlanPurchase(
  channel: string,
  onCredited: (plan: BillingMe['plan']) => void,
  onBambooCredited?: (balance: number) => void,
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
  const onBambooCreditedRef = useRef(onBambooCredited)
  useEffect(() => {
    onBambooCreditedRef.current = onBambooCredited
  })

  const buy = useCallback(
    async (plan: Plan, discountCode?: string) => {
      if (buyingId) return
      setBuyingId(plan.id)
      try {
        if (store) {
          const [{ redirect_url }, me] = await Promise.all([
            billingApi.checkout(plan.id, channel, discountCode),
            billingApi.getMe(),
          ])
          setPending({
            itemId: plan.id, link: redirect_url,
            landed: planLanded(plan.key, me.plan),
            onLanded: (now) => onCreditedRef.current(now.plan),
          })
          setBuyingId(null)
        } else {
          const { redirect_url } = await billingApi.checkout(plan.id, channel, discountCode)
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
    async (pack: CreditPack, discountCode?: string) => {
      if (buyingId) return
      setBuyingId(pack.id)
      try {
        if (store) {
          const [{ redirect_url }, me] = await Promise.all([
            billingApi.checkoutPack(pack.id, channel, discountCode),
            billingApi.getMe(),
          ])
          const before = me.credits?.balance ?? 0
          setPending({
            itemId: pack.id, link: redirect_url,
            landed: (now) => bambooArrived(before, now),
            onLanded: (now) => onBambooCreditedRef.current?.(now.credits?.balance ?? 0),
          })
          setBuyingId(null)
        } else {
          const { redirect_url } = await billingApi.checkoutPack(pack.id, channel, discountCode)
          window.location.href = redirect_url
        }
      } catch (e) {
        toast.show(errorMessage(e, 'شروع خرید ناموفق بود.'))
        setBuyingId(null)
      }
    },
    [buyingId, store, channel, toast],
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
        if (pending!.landed(me)) {
          setPending(null)
          pending!.onLanded(me)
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
