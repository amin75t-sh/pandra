import { useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppIcon } from '../../shared/icons/AppIcon'
import { StatusBar } from '../../shared/components/StatusBar'
import { lockScreen } from '../../shared/data/mockData'
import type { Notification } from '../../shared/data/mockData'

/**
 * Smart notifications, rendered as a phone lock-screen. Big clock, a stack of
 * dismissible AI notifications (tap to dismiss with a slide-out), and the
 * flashlight/camera quick actions. Full-bleed; no app chrome.
 */
export function NotificationsPage() {
  const nav = useNavigate()
  const [items, setItems] = useState<Notification[]>(lockScreen.notifications)
  const [dismissing, setDismissing] = useState<number[]>([])

  function dismiss(id: number) {
    setDismissing((prev) => [...prev, id])
    window.setTimeout(() => {
      setItems((prev) => prev.filter((n) => n.id !== id))
      setDismissing((prev) => prev.filter((x) => x !== id))
    }, 220)
  }

  return (
    <Box
      sx={{
        minHeight: '100dvh',
        bgcolor: tokens.bg,
        display: 'flex',
        justifyContent: 'center',
      }}
    >
      <Box
        sx={{
          width: '100%',
          maxWidth: 430,
          minHeight: '100dvh',
          bgcolor: '#ffffff',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <StatusBar />
        <Box
          className="ta-lock-screen"
          sx={{ flex: 1, p: '34px 18px 25px', display: 'flex', flexDirection: 'column', backgroundColor: '#ffffff' }}
        >
          {/* Clock */}
          <Box className="ta-lock-time" sx={{ textAlign: 'center', m: '16px 0 30px' }}>
            <Typography component="strong" dir="ltr" sx={{ display: 'block', fontSize: 67, lineHeight: 1, letterSpacing: '-0.05em', fontWeight: 500 }}>
              {lockScreen.time}
            </Typography>
            <Typography component="span" sx={{ display: 'block', mt: '8px', color: tokens.navySoft, fontSize: 14 }}>
              {lockScreen.date}
            </Typography>
          </Box>

          {/* Notifications */}
          <Box className="ta-notification-stack" sx={{ display: 'grid', gap: '10px' }}>
            {items.map((n) => (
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
                className={`ta-notification ${dismissing.includes(n.id) ? 'dismissed' : ''}`}
                sx={{
                  p: '13px',
                  display: 'grid',
                  gridTemplateColumns: '42px 1fr',
                  gap: '10px',
                  backgroundColor: 'rgba(255,255,255,0.82)',
                  backdropFilter: 'blur(14px)',
                  border: `1px solid ${tokens.border}`,
                  borderRadius: '18px',
                  cursor: 'pointer',
                  transition: 'opacity .2s ease, transform .2s ease',
                  ...(dismissing.includes(n.id) && { opacity: 0, transform: 'translateX(-40px)' }),
                }}
              >
                <Box
                  className="ta-app-icon"
                  sx={{ width: 42, height: 42, borderRadius: '13px', display: 'grid', placeItems: 'center', color: '#ffffff', backgroundColor: '#0f766e' }}
                >
                  <AppIcon name="robot" sx={{ '& svg': { width: 26, height: 26 } }} />
                </Box>
                <Box>
                  <Box className="ta-notification-head" sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '3px' }}>
                    <Typography component="strong" dir="ltr" sx={{ fontSize: 12 }}>
                      StudyAI
                    </Typography>
                    <Typography component="span" dir="ltr" sx={{ color: tokens.muted, fontSize: 9 }}>
                      {n.time}
                    </Typography>
                  </Box>
                  <Typography component="p" sx={{ m: 0, color: tokens.navySoft, fontSize: '10.5px', lineHeight: 1.7 }}>
                    {n.text}
                  </Typography>
                </Box>
              </Box>
            ))}
            {items.length === 0 && (
              <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: 4 }}>
                همهٔ اعلان‌ها بررسی شدند.
              </Typography>
            )}
          </Box>

          {/* Quick actions */}
          <Box className="ta-lock-actions" sx={{ mt: 'auto', display: 'flex', justifyContent: 'space-between' }}>
            <Box
              component="button"
              type="button"
              aria-label="چراغ‌قوه"
              onClick={() => nav(-1)}
              sx={{
                width: 48,
                height: 48,
                border: 0,
                borderRadius: '50%',
                display: 'grid',
                placeItems: 'center',
                backgroundColor: 'rgba(16,42,42,0.12)',
                color: tokens.fg,
                backdropFilter: 'blur(12px)',
                cursor: 'pointer',
              }}
            >
              <AppIcon name="flashlight" sx={{ '& svg': { width: 21, height: 21 } }} />
            </Box>
            <Box
              component="button"
              type="button"
              aria-label="دوربین"
              onClick={() => nav(-1)}
              sx={{
                width: 48,
                height: 48,
                border: 0,
                borderRadius: '50%',
                display: 'grid',
                placeItems: 'center',
                backgroundColor: 'rgba(16,42,42,0.12)',
                color: tokens.fg,
                backdropFilter: 'blur(12px)',
                cursor: 'pointer',
              }}
            >
              <AppIcon name="camera" sx={{ '& svg': { width: 21, height: 21 } }} />
            </Box>
          </Box>
        </Box>
      </Box>
    </Box>
  )
}
