import { useEffect, useState } from 'react'
import { Box, CircularProgress, Drawer, Typography } from '@mui/material'
import { HugeiconsIcon } from '@hugeicons/react'
import { Rocket01Icon, SparklesIcon } from '@hugeicons/core-free-icons'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { applyUpdate } from '../../shared/pwa/serviceWorker'
import { useAppUpdate } from '../../shared/pwa/useAppUpdate'
import type { PendingUpdate } from '../../shared/pwa/useAppUpdate'
import { tokens } from '../../theme/tokens'

const COPY = {
  optional: {
    title: 'نسخهٔ جدید پاندرابات آماده است',
    body: 'با به‌روزرسانی، آخرین امکانات و رفع اشکال‌ها را داری. فقط چند ثانیه طول می‌کشد.',
  },
  force: {
    title: 'برای ادامه، اپ را به‌روز کن',
    body: 'این نسخه از پاندرابات دیگر پشتیبانی نمی‌شود. برای ادامهٔ استفاده، به‌روزرسانی لازم است.',
  },
}

/**
 * Global "new version" sheet — mounted once in `AppProviders`, so it reaches
 * every screen, the login flow included.
 *
 * Optional updates can be put off with «بعداً» (until the app is next
 * opened). A forced one cannot be dismissed at all: no handle, no backdrop
 * close, no Escape, no secondary button. It sits above `UpgradeSheet` so a
 * paywall opening underneath can never cover it.
 */
export function AppUpdateSheet() {
  const { pending, visible, dismiss } = useAppUpdate()
  const [updating, setUpdating] = useState(false)
  // Keep the last content through MUI's exit transition (see UpgradeSheet).
  const [shown, setShown] = useState<PendingUpdate | null>(null)

  useEffect(() => {
    if (pending) setShown(pending)
  }, [pending])

  const force = Boolean(shown?.force)
  const copy = force ? COPY.force : COPY.optional
  const notes = shown?.notes?.trim()

  async function update() {
    setUpdating(true)
    try {
      await applyUpdate()
    } catch {
      // applyUpdate ends in a reload on every path; reaching here means it
      // could not even start — let the learner try again.
      setUpdating(false)
    }
  }

  return (
    <Drawer
      anchor="bottom"
      open={visible}
      // No onClose while forced: Escape and the backdrop then do nothing.
      onClose={force || updating ? undefined : dismiss}
      sx={{ zIndex: (theme) => theme.zIndex.modal + 10 }}
      slotProps={{
        paper: {
          role: 'dialog',
          'aria-labelledby': 'app-update-title',
          sx: {
            maxWidth: 430,
            mx: 'auto',
            borderTopLeftRadius: '24px',
            borderTopRightRadius: '24px',
            px: '20px',
            pt: '10px',
            pb: 'calc(16px + env(safe-area-inset-bottom, 0px))',
            bgcolor: tokens.bg,
          },
        },
      }}
    >
      <Box aria-hidden="true" sx={{ width: 40, height: 4, borderRadius: '99px', bgcolor: force ? 'transparent' : tokens.border, mx: 'auto', mb: '18px' }} />

      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center' }}>
        <Box
          sx={{
            width: 72,
            height: 72,
            mb: '14px',
            display: 'grid',
            placeItems: 'center',
            borderRadius: '9999px',
            bgcolor: force ? tokens.warningPale : tokens.accentPale,
            boxShadow: `0 0 0 8px ${force ? tokens.warningSoft : tokens.accentSoft}`,
          }}
        >
          <HugeiconsIcon icon={Rocket01Icon} size={34} color={force ? tokens.warningText : tokens.accentStrong} />
        </Box>

        {force && (
          <Box sx={{ mb: '8px', px: '10px', height: 24, display: 'inline-flex', alignItems: 'center', borderRadius: '9999px', bgcolor: tokens.warningPale, color: tokens.warningText, fontSize: 11, fontWeight: 700 }}>
            به‌روزرسانی ضروری
          </Box>
        )}

        <Typography id="app-update-title" component="h2" sx={{ m: 0, fontSize: 17, fontWeight: 800, lineHeight: '28px', color: tokens.fg }}>
          {copy.title}
        </Typography>
        <Typography sx={{ mt: '6px', fontSize: 13, lineHeight: 1.9, color: tokens.muted }}>
          {copy.body}
        </Typography>
      </Box>

      {notes && (
        <Box sx={{ mt: '16px', p: '12px 14px', borderRadius: `${tokens.radius}px`, border: `1px solid ${tokens.border}`, bgcolor: tokens.surface }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', mb: '6px' }}>
            <HugeiconsIcon icon={SparklesIcon} size={16} color={tokens.accent} />
            <Typography sx={{ fontSize: 13, fontWeight: 700, color: tokens.fg }}>چه چیزهایی تازه است</Typography>
          </Box>
          <Typography sx={{ fontSize: 13, lineHeight: 1.9, color: tokens.muted, whiteSpace: 'pre-line', maxHeight: '30vh', overflowY: 'auto' }}>
            {notes}
          </Typography>
        </Box>
      )}

      <Box sx={{ mt: '20px', display: 'grid', gap: '8px' }}>
        <PrimaryButton onClick={() => void update()} disabled={updating}>
          {updating ? (
            <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
              <CircularProgress size={18} color="inherit" />
              در حال به‌روزرسانی…
            </Box>
          ) : (
            'به‌روزرسانی'
          )}
        </PrimaryButton>
        {!force && (
          <SecondaryButton onClick={dismiss} disabled={updating}>
            بعداً
          </SecondaryButton>
        )}
      </Box>
    </Drawer>
  )
}
