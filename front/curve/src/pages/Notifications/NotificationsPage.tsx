import { useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppIcon } from '../../shared/icons/AppIcon'
import type { IconName } from '../../shared/icons/AppIcon'
import { IconButton } from '../../shared/components/IconButton'
import { toFa } from '../../utils/faDigits'
import { alerts as seedAlerts } from '../../shared/data/mockData'
import type { AlertKind, Notification } from '../../shared/data/mockData'

/**
 * In-app alerts screen. A real notifications page (no iOS lock-screen framing):
 * a back header, an unread counter with "clear all", and a scrollable stack of
 * categorised alert cards. Each `kind` gets its own icon + accent so the list
 * reads across the 70/20/10 palette (teal / amber / coral) instead of mono-teal.
 */
const KIND_META: Record<AlertKind, { icon: IconName; fg: string; bg: string }> = {
  review: { icon: 'book', fg: tokens.tealDark, bg: tokens.aquaSoft },
  streak: { icon: 'flame', fg: '#b45309', bg: tokens.amberSoft },
  quiz: { icon: 'target', fg: '#e11d48', bg: tokens.coralSoft },
  roadmap: { icon: 'map', fg: tokens.tealDark, bg: tokens.aquaSoft },
}

export function NotificationsPage() {
  const nav = useNavigate()
  const [items, setItems] = useState<Notification[]>(seedAlerts)
  const [dismissing, setDismissing] = useState<number[]>([])

  const unread = useMemo(() => items.filter((n) => n.unread).length, [items])

  function dismiss(id: number) {
    setDismissing((prev) => [...prev, id])
    window.setTimeout(() => {
      setItems((prev) => prev.filter((n) => n.id !== id))
      setDismissing((prev) => prev.filter((x) => x !== id))
    }, 220)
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
          sx={{ display: 'flex', alignItems: 'center', gap: 1, minHeight: 48, mb: '14px' }}
        >
          <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={() => nav('/app/home')} />
          <Box sx={{ flex: 1 }}>
            <Typography component="h1" sx={{ m: 0, fontSize: 20, fontWeight: 800, letterSpacing: '-0.02em' }}>
              اعلان‌ها
            </Typography>
            <Typography sx={{ mt: '1px', color: tokens.muted, fontSize: 12 }}>
              {unread > 0 ? `${toFa(unread)} اعلان خوانده‌نشده` : 'همه‌چیز به‌روز است'}
            </Typography>
          </Box>
          {items.length > 0 && (
            <Box
              component="button"
              type="button"
              onClick={() => setItems([])}
              sx={{
                border: `1px solid ${tokens.coralBorder}`,
                borderRadius: '99px',
                px: '11px',
                py: '6px',
                fontSize: 11,
                fontWeight: 700,
                color: '#e11d48',
                backgroundColor: tokens.coralPale,
                cursor: 'pointer',
                fontFamily: 'inherit',
                whiteSpace: 'nowrap',
              }}
            >
              پاک کردن همه
            </Box>
          )}
        </Box>

        {/* Alert stack */}
        <Box sx={{ display: 'grid', gap: '10px' }}>
          {items.map((n) => {
            const meta = KIND_META[n.kind]
            const going = dismissing.includes(n.id)
            return (
              <Box
                key={n.id}
                component="article"
                tabIndex={0}
                onClick={() => dismiss(n.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    dismiss(n.id)
                  }
                }}
                sx={{
                  position: 'relative',
                  p: '13px',
                  display: 'grid',
                  gridTemplateColumns: '44px 1fr',
                  gap: '12px',
                  alignItems: 'start',
                  backgroundColor: '#ffffff',
                  border: `1px solid ${tokens.border}`,
                  borderRadius: '18px',
                  cursor: 'pointer',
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
                <Box sx={{ minWidth: 0 }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', mb: '3px' }}>
                    <Typography component="strong" sx={{ fontSize: 13, fontWeight: 800, display: 'flex', alignItems: 'center', gap: '6px' }}>
                      {n.title}
                      {n.unread && (
                        <Box aria-hidden="true" sx={{ width: 7, height: 7, borderRadius: '50%', backgroundColor: tokens.coral }} />
                      )}
                    </Typography>
                    <Typography component="span" sx={{ color: tokens.muted, fontSize: 10, whiteSpace: 'nowrap' }}>
                      {n.time}
                    </Typography>
                  </Box>
                  <Typography component="p" sx={{ m: 0, color: tokens.navySoft, fontSize: 12, lineHeight: 1.7 }}>
                    {n.text}
                  </Typography>
                </Box>
              </Box>
            )
          })}

          {items.length === 0 && (
            <Box sx={{ textAlign: 'center', color: tokens.muted, mt: '48px' }}>
              <Box sx={{ mb: '12px' }}>
                <AppIcon name="bell" sx={{ color: tokens.teal, '& svg': { width: 40, height: 40 } }} />
              </Box>
              <Typography sx={{ fontSize: 13 }}>همهٔ اعلان‌ها بررسی شدند.</Typography>
            </Box>
          )}
        </Box>
      </Box>
    </Box>
  )
}
