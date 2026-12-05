import { useCallback, useState } from 'react'
import { Box, Typography, CircularProgress } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppIcon } from '../../shared/icons/AppIcon'
import type { IconName } from '../../shared/icons/AppIcon'
import { ErrorState } from '../../shared/components/ErrorState'
import { useToast } from '../../shared/components/Toast'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { errorMessage } from '../../shared/api/client'
import {
  listNotifications, markNotificationRead, markAllNotificationsRead, deleteNotification,
  reportWinbackClick,
} from '../../shared/api/accountApi'
import type { AppNotification, NotificationList } from '../../shared/api/accountApi'
import { toFa } from '../../utils/faDigits'
import { relativeFa } from '../../utils/faDate'

/**
 * Each notification `type` gets its own icon + accent so the list reads across
 * the 70/20/10 palette (teal / amber / coral) instead of mono-teal. Unknown
 * types from the backend fall back to the neutral teal treatment.
 */
const KIND_META: Record<string, { icon: IconName; fg: string; bg: string }> = {
  review: { icon: 'book', fg: tokens.accent, bg: tokens.aquaSoft },
  streak: { icon: 'flame', fg: tokens.amberText, bg: tokens.amberSoft },
  quiz: { icon: 'target', fg: tokens.error1, bg: tokens.coralSoft },
  roadmap: { icon: 'map', fg: tokens.accent, bg: tokens.aquaSoft },
  roadmap_ready: { icon: 'map', fg: tokens.accent, bg: tokens.aquaSoft },
  lesson_ready: { icon: 'book', fg: tokens.accent, bg: tokens.aquaSoft },
  referral_reward: { icon: 'medal', fg: tokens.amberText, bg: tokens.amberSoft },
  winback: { icon: 'bell', fg: tokens.amberText, bg: tokens.amberSoft },
}
const DEFAULT_META = { icon: 'bell' as IconName, fg: tokens.accent, bg: tokens.aquaSoft }

/**
 * In-app alerts screen — the learner's real notifications.
 *
 * Tapping a card marks it read (and follows its roadmap link when it has one);
 * dismissal is a separate, explicit button so a stray tap can't destroy an
 * alert. Every dismissal is optimistic and offers «بازگردانی» via the toast,
 * restoring the row if the delete failed or wasn't wanted.
 */
export function NotificationsPage() {
  const nav = useNavigate()
  const toast = useToast()
  useDocumentTitle('اعلان‌ها')

  const res = useAsync(useCallback(() => listNotifications(), []), {
    fallbackMessage: 'دریافت اعلان‌ها ناموفق بود.',
  })
  const [leaving, setLeaving] = useState<string[]>([])

  const items = res.data?.notifications ?? []
  const unread = res.data?.unreadCount ?? 0

  /** Apply a local patch to the loaded list, keeping unreadCount consistent. */
  const patchList = useCallback(
    (fn: (list: AppNotification[]) => AppNotification[]) =>
      res.setData((prev: NotificationList | null) => {
        if (!prev) return prev
        const notifications = fn(prev.notifications)
        return { notifications, unreadCount: notifications.filter((n) => !n.read).length }
      }),
    [res],
  )

  async function open(n: AppNotification) {
    if (!n.read) {
      patchList((list) => list.map((x) => (x.id === n.id ? { ...x, read: true } : x)))
      try {
        await markNotificationRead(n.id)
      } catch {
        // Cosmetic only — the next load re-reads the true state.
      }
    }
    const roadmapId = n.payload?.roadmap_id
    const nodeId = n.payload?.node_id
    const sendId = n.payload?.send_id
    if (typeof sendId === 'string') {
      void reportWinbackClick(sendId).catch(() => {})
    }
    if (typeof roadmapId === 'string') {
      nav(typeof nodeId === 'string'
        ? `/app/roadmap/${roadmapId}/lesson/${nodeId}`
        : `/app/roadmap/${roadmapId}`)
      return
    }
    const path = n.payload?.path
    if (typeof path === 'string' && path.startsWith('/') && !path.startsWith('//')) {
      nav(path)
    }
  }

  async function dismiss(n: AppNotification) {
    setLeaving((prev) => [...prev, n.id])
    // Let the slide-out animation finish before the row leaves the list.
    window.setTimeout(() => {
      patchList((list) => list.filter((x) => x.id !== n.id))
      setLeaving((prev) => prev.filter((x) => x !== n.id))
    }, 220)

    try {
      await deleteNotification(n.id)
      // Restoring means re-creating a row the backend no longer has, so undo
      // here just puts it back on screen until the next refresh — honest about
      // what it can do, and enough to recover from a mis-tap in the moment.
      toast.showUndo('اعلان حذف شد', () =>
        patchList((list) => [n, ...list.filter((x) => x.id !== n.id)]),
      )
    } catch (e) {
      patchList((list) => (list.some((x) => x.id === n.id) ? list : [n, ...list]))
      toast.show(errorMessage(e, 'حذف اعلان ناموفق بود.'))
    }
  }

  async function markAllRead() {
    const previous = items
    patchList((list) => list.map((n) => ({ ...n, read: true })))
    try {
      res.setData(await markAllNotificationsRead())
    } catch (e) {
      patchList(() => previous)
      toast.showRetry(errorMessage(e, 'به‌روزرسانی ناموفق بود.'), () => void markAllRead())
    }
  }

  return (
    <Box sx={{ minHeight: '100dvh', bgcolor: tokens.bg, display: 'flex', justifyContent: 'center' }}>
      <Box
        sx={{
          width: '100%',
          maxWidth: 430,
          minHeight: '100dvh',
          bgcolor: tokens.bg,
          borderInline: `1px solid ${tokens.border}`,
          display: 'flex',
          flexDirection: 'column',
          px: '18px',
          pt: '20px',
          pb: '28px',
        }}
      >
        {/* Header */}
        <Box
          component="header"
          sx={{
            display: 'flex', alignItems: 'center', gap: '10px',
            borderRadius: `${tokens.radiusLg}px`, backgroundColor: tokens.primary1,
            px: '14px', py: '12px', mb: '14px',
          }}
        >
          <Box
            component="button"
            type="button"
            aria-label="بازگشت"
            onClick={() => nav('/app/home')}
            sx={{
              flex: 'none', width: 36, height: 36, display: 'grid', placeItems: 'center',
              borderRadius: '12px', border: 0, backgroundColor: 'rgba(255,255,255,0.12)', color: tokens.surface,
              cursor: 'pointer', '&:active': { backgroundColor: 'rgba(255,255,255,0.2)' },
            }}
          >
            <AppIcon name="back" sx={{ '& svg': { width: 16, height: 16 } }} />
          </Box>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography component="h1" sx={{ m: 0, fontSize: 17, fontWeight: 800, letterSpacing: '-0.02em', color: tokens.accentOn }}>
              اعلان‌ها
            </Typography>
            <Typography sx={{ mt: '2px', color: 'rgba(255,255,255,0.72)', fontSize: 11.5 }}>
              {unread > 0 ? `${toFa(unread)} اعلان خوانده‌نشده` : 'همه‌چیز به‌روز است'}
            </Typography>
          </Box>
          {unread > 0 && (
            <Box
              component="button"
              type="button"
              onClick={markAllRead}
              sx={{
                flex: 'none',
                border: 0,
                borderRadius: '99px',
                px: '11px',
                py: '7px',
                fontSize: 11,
                fontWeight: 700,
                color: tokens.accent,
                backgroundColor: tokens.surface,
                cursor: 'pointer',
                fontFamily: 'inherit',
                whiteSpace: 'nowrap',
                '&:focus-visible': { outline: `2px solid ${tokens.accentOn}`, outlineOffset: 2 },
              }}
            >
              خواندن همه
            </Box>
          )}
        </Box>

        {res.loading && !res.data ? (
          <Box sx={{ display: 'grid', placeItems: 'center', mt: '48px' }}>
            <CircularProgress size={26} />
          </Box>
        ) : res.error ? (
          <ErrorState message={res.error} onRetry={() => void res.reload()} />
        ) : (
          <Box sx={{ display: 'grid', gap: '10px' }}>
            {items.map((n) => {
              const meta = KIND_META[n.type] ?? DEFAULT_META
              const going = leaving.includes(n.id)
              return (
                <Box
                  key={n.id}
                  component="article"
                  sx={{
                    position: 'relative',
                    p: '13px',
                    display: 'grid',
                    gridTemplateColumns: '44px 1fr auto',
                    gap: '12px',
                    alignItems: 'start',
                    backgroundColor: tokens.surface,
                    border: `1px solid ${n.read ? tokens.border : tokens.coralBorder}`,
                    borderRadius: '18px',
                    transition: 'opacity .2s ease, transform .2s ease',
                    ...(going && { opacity: 0, transform: 'translateX(-40px)' }),
                  }}
                >
                  <Box
                    sx={{
                      width: 44,
                      height: 44,
                      borderRadius: '13px',
                      display: 'grid',
                      placeItems: 'center',
                      color: meta.fg,
                      backgroundColor: meta.bg,
                    }}
                  >
                    <AppIcon name={meta.icon} sx={{ '& svg': { width: 22, height: 22 } }} />
                  </Box>

                  {/* The card body is the "open" affordance. */}
                  <Box
                    component="button"
                    type="button"
                    onClick={() => void open(n)}
                    sx={{
                      minWidth: 0,
                      p: 0,
                      border: 0,
                      background: 'transparent',
                      textAlign: 'start',
                      cursor: 'pointer',
                      fontFamily: 'inherit',
                      color: 'inherit',
                      '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2, borderRadius: '8px' },
                    }}
                  >
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', mb: '3px' }}>
                      <Typography component="strong" sx={{ fontSize: 13, fontWeight: 800, display: 'flex', alignItems: 'center', gap: '6px' }}>
                        {n.title}
                        {!n.read && (
                          <Box aria-label="خوانده‌نشده" sx={{ width: 7, height: 7, borderRadius: '50%', backgroundColor: tokens.coral }} />
                        )}
                      </Typography>
                      <Typography component="span" sx={{ color: tokens.muted, fontSize: 11, whiteSpace: 'nowrap' }}>
                        {relativeFa(n.createdAt)}
                      </Typography>
                    </Box>
                    {n.body && (
                      <Typography component="p" sx={{ m: 0, color: tokens.navySoft, fontSize: 12, lineHeight: 1.7 }}>
                        {n.body}
                      </Typography>
                    )}
                  </Box>

                  {/* Dismissal is explicit, never a side effect of tapping the card.
                      A bare "×" glyph, not AppIcon's "check" — a checkmark reads as
                      confirm/done, which is the opposite of what this button does. */}
                  <Box
                    component="button"
                    type="button"
                    aria-label={`حذف اعلان ${n.title}`}
                    onClick={() => void dismiss(n)}
                    sx={{
                      width: 32,
                      height: 32,
                      display: 'grid',
                      placeItems: 'center',
                      border: 0,
                      borderRadius: '10px',
                      backgroundColor: 'transparent',
                      color: tokens.muted,
                      fontSize: 18,
                      lineHeight: 1,
                      cursor: 'pointer',
                      '&:hover': { backgroundColor: tokens.aquaPale, color: tokens.fg },
                      '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                    }}
                  >
                    ×
                  </Box>
                </Box>
              )
            })}

            {items.length === 0 && (
              <Box sx={{ textAlign: 'center', color: tokens.muted, mt: '48px' }}>
                <Box sx={{ mb: '12px' }}>
                  <AppIcon name="bell" sx={{ color: tokens.teal, '& svg': { width: 40, height: 40 } }} />
                </Box>
                <Typography sx={{ fontSize: 13 }}>هنوز اعلانی نداری.</Typography>
              </Box>
            )}
          </Box>
        )}
      </Box>
    </Box>
  )
}
