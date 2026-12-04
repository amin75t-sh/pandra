import { useEffect, useRef, useState } from 'react'
import { Box, CircularProgress, Drawer, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { PrimaryButton } from '../../shared/components/Buttons'
import { Paywall } from '../../shared/components/Paywall'
import { useToast } from '../../shared/components/Toast'
import { AppIcon } from '../../shared/icons/AppIcon'
import { PAYMENT_REQUIRED_EVENT } from '../../shared/api/client'
import type { PaymentRequiredDetail } from '../../shared/api/client'
import { billingApi, billingChannel } from '../../shared/api/billingApi'
import type { BillingMe, CreditPack, FeatureState, Plan } from '../../shared/api/billingApi'
import { bambooOfferLine, creditsWallLine, formatBamboo, packsThatHelp, plansThatHelp, upgradeSheetCopy, resetsAtLabel } from '../../shared/api/billingMappers'
import { router } from '../router'
import { refreshBambooBalance } from '../../shared/hooks/useBambooBalance'

/** What the paywall needs, fetched each time the sheet opens. */
interface Offer {
  channel: string
  plans: Plan[]
  packs: CreditPack[]
  balance: number
  /** The learner's current plan, unfiltered: what a purchase would end. */
  plan: BillingMe['plan']
  canPay: boolean
  /** Whether this channel can honour a discount code (Bazaar, feature
   *  configured) — straight from `getPlans`, never assumed. */
  dynamicDiscount: boolean
  labels: Record<string, string>
  features: Record<string, FeatureState>
}

/**
 * Global upgrade sheet — the one place a spent quota or an out-of-plan
 * feature is handled, instead of every screen re-inventing it. Opens on
 * `PAYMENT_REQUIRED_EVENT`, which fires on every 402 from both `apiFetch` and
 * the tutor's streaming path (see `client.ts`) — so mid-chat, the plans are
 * right there and buying one never leaves the conversation.
 *
 * The plans are fetched on open, not on mount: this mounts once at startup
 * for every visitor, and the payment channel (browser or the Android app) is
 * only settled once `main.tsx` has read the launch. When nothing can be sold
 * here — no plan that lifts this particular wall, no gateway for this
 * channel, or the fetch failed — it falls back to the backend's own message.
 *
 * Mounted once in `AppProviders`, alongside the 401 listener — which sits
 * *outside* `<RouterProvider>` (see `App.tsx`), so `useNavigate()` isn't
 * available here. Navigation goes through the router instance's own
 * `.navigate()` instead, the same imperative escape hatch React Router
 * documents for code outside the component tree.
 */
export function UpgradeSheet() {
  const toast = useToast()
  // `open` is separate from `detail`/`offer` on purpose: MUI's `Drawer` keeps
  // rendering its children through its own exit transition, so clearing the
  // content on close would visibly blank the sheet mid-slide. The last
  // content outlives `open` (like `ProgressSheet`'s `progress` prop).
  const [detail, setDetail] = useState<PaymentRequiredDetail | null>(null)
  const [open, setOpen] = useState(false)
  const [offer, setOffer] = useState<Offer | null>(null)
  const [loading, setLoading] = useState(false)
  const [openKey, setOpenKey] = useState(0)
  // Bumped per open; an answer for an earlier open is dropped.
  const openId = useRef(0)

  useEffect(() => {
    const onPaymentRequired = (e: Event) => {
      const id = ++openId.current
      setOpenKey(id)
      const wall = (e as CustomEvent<PaymentRequiredDetail>).detail
      setDetail(wall)
      setOpen(true)
      setOffer(null)
      setLoading(true)
      const channel = billingChannel()
      Promise.all([billingApi.getPlans(channel), billingApi.getMe()])
        .then(([res, me]) => {
          if (id !== openId.current) return
          const labels = Object.fromEntries(
            Object.entries(me.features).map(([key, f]) => [key, f.label_fa]),
          )
          // Only plans that lift this wall: selling one that leaves the
          // learner where they are would be worse than selling nothing.
          const plans = plansThatHelp(res.plans, wall ?? {})
          // Bamboo only when this wall can be passed with it: the feature has
          // a bamboo price, and a pack plus the balance covers one use. (On a
          // legacy quota subscription the backend sends no price.)
          const packs = packsThatHelp(res.credit_packs ?? [], wall ?? {})
          setOffer({ channel, plans, packs, balance: me.credits?.balance ?? 0, plan: me.plan,
                     canPay: res.gateways.length > 0, dynamicDiscount: res.dynamic_discount ?? false,
                     labels, features: me.features })
        })
        .catch(() => {
          // The message-only fallback below is the whole answer here.
        })
        .finally(() => {
          if (id === openId.current) setLoading(false)
        })
    }
    window.addEventListener(PAYMENT_REQUIRED_EVENT, onPaymentRequired)
    return () => window.removeEventListener(PAYMENT_REQUIRED_EVENT, onPaymentRequired)
  }, [])

  // The sheet belongs to the screen that hit the wall: leaving it (Back, a
  // tab, any navigation) closes the sheet. Keyed on `location.key` because
  // the router also notifies on loading/idle changes within one location,
  // and a 402 that lands just after a navigation must not close at once.
  useEffect(() => {
    let key = router.state.location.key
    return router.subscribe((state) => {
      if (state.location.key === key) return
      key = state.location.key
      setOpen(false)
    })
  }, [])

  const close = () => setOpen(false)

  // Narrow on `code` before trusting `resets_at` — it's only populated for
  // QUOTA_EXCEEDED (PLAN_REQUIRED only ever carries {feature}).
  const resets = detail?.code === 'QUOTA_EXCEEDED' ? resetsAtLabel(detail.resets_at) : null
  const sellable = offer && offer.canPay && (offer.plans.length > 0 || offer.packs.length > 0) ? offer : null
  // Bamboo is mentioned only when a pack is actually offered below.
  const bambooOnSale = (sellable?.packs.length ?? 0) > 0
  const copy = detail && upgradeSheetCopy(detail, bambooOnSale)
  // A spent-bamboo wall always states its price and balance; any other wall
  // mentions bamboo only when a pack is on offer.
  const bamboo = detail?.scope === 'credits' ? creditsWallLine(detail) || null
    : detail && bambooOnSale ? bambooOfferLine(detail) : null

  const heading = copy && (
    <Box sx={{ textAlign: 'center', mb: '20px' }}>
      <Box
        component="img"
        src="/pwa-192x192.png"
        alt=""
        sx={{
          width: 72, height: 72, borderRadius: '20px', display: 'block', mx: 'auto', mb: '14px',
          border: `1px solid ${tokens.border}`,
        }}
      />
      <Typography component="h2" sx={{ m: 0, fontSize: 19, fontWeight: 800, color: tokens.fg }}>
        {copy.title}
      </Typography>
      {copy.body && (
        <Typography sx={{ mt: '6px', color: tokens.muted, fontSize: 12.5, lineHeight: 1.9 }}>
          {copy.body}
        </Typography>
      )}
      {resets && (
        <Typography sx={{ mt: '4px', color: tokens.faint, fontSize: 11 }}>
          بازنشانی: {resets}
        </Typography>
      )}
      {bamboo && (
        <Typography sx={{ mt: '6px', color: tokens.fg, fontSize: 12.5, fontWeight: 700 }}>
          {bamboo}
        </Typography>
      )}
    </Box>
  )

  return (
    <Drawer
      anchor="bottom"
      open={open}
      onClose={close}
      slotProps={{
        paper: {
          sx: {
            maxWidth: 430, mx: 'auto',
            maxHeight: '92vh',
            '@supports (height: 100dvh)': { maxHeight: '92dvh' },
            display: 'flex', flexDirection: 'column',
            borderTopLeftRadius: '24px', borderTopRightRadius: '24px',
            px: '18px', pt: '10px',
            pb: 'calc(14px + env(safe-area-inset-bottom, 0px))',
            bgcolor: tokens.bg,
          },
        },
      }}
    >
      <Box sx={{ position: 'relative', flexShrink: 0, height: 34 }}>
        <Box aria-hidden="true" sx={{ width: 40, height: 4, borderRadius: '99px', bgcolor: tokens.border, mx: 'auto', mt: '2px' }} />
        <Box
          component="button"
          type="button"
          onClick={close}
          aria-label="بستن"
          sx={{
            position: 'absolute', top: 0, insetInlineEnd: 0,
            width: 32, height: 32, borderRadius: '99px', border: 0, cursor: 'pointer',
            display: 'grid', placeItems: 'center',
            bgcolor: tokens.surfaceSunk, color: tokens.muted,
            '& svg': { width: 16, height: 16 },
          }}
        >
          <AppIcon name="close" />
        </Box>
      </Box>

      {copy && (sellable ? (
        <Paywall
          // A fresh paywall per open: the selection and any pending store
          // purchase belong to the moment the learner hit the wall.
          key={openKey}
          plans={sellable.plans}
          packs={sellable.packs}
          balance={sellable.balance}
          labels={sellable.labels}
          current={sellable.features}
          channel={sellable.channel}
          currentPlan={sellable.plan}
          canPay
          dynamicDiscount={sellable.dynamicDiscount}
          highlight={detail?.feature}
          header={heading}
          onCredited={(plan) => {
            toast.show(`اشتراک «${plan.title_fa}» فعال شد.`)
            close()
          }}
          onBambooCredited={(balance) => {
            refreshBambooBalance()
            toast.show(`موجودی بامبوی شما ${formatBamboo(balance)} شد.`)
            close()
          }}
          onLegal={() => {
            close()
            void router.navigate('/app/profile/legal')
          }}
        />
      ) : (
        <>
          {heading}
          {loading ? (
            <Box sx={{ display: 'grid', placeItems: 'center', py: '28px' }}>
              <CircularProgress size={24} />
            </Box>
          ) : (
            <PrimaryButton onClick={close}>متوجه شدم</PrimaryButton>
          )}
        </>
      ))}
    </Drawer>
  )
}
