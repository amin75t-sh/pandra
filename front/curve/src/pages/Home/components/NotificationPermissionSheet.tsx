import { useEffect, useState } from 'react'
import { Box, Drawer, Typography } from '@mui/material'
import { PrimaryButton, SecondaryButton } from '../../../shared/components/Buttons'
import { AppIcon } from '../../../shared/icons/AppIcon'
import {
  dismissNotificationPrompt,
  getPendingNotificationPrompt,
  NOTIFICATION_PERMISSION_URL,
} from '../../../shared/push/notificationPrompt'
import type { NotificationPromptMode } from '../../../utils/storage'
import { tokens } from '../../../theme/tokens'
import pandaReading from '../../../assets/mascot/panda-reading.webp'

/** Short beat after Home paints so the learner sees the loaded app behind the sheet. */
const REVEAL_DELAY_MS = 280

const COPY = {
  dialog: {
    eyebrow: 'اعلان‌ها',
    title: 'خبرهای مهم رو از دست نده',
    body: 'وقتی درس یا نقشهٔ راهت آماده شد، همین‌جا خبرت می‌کنیم.',
    primary: 'روشن کردن اعلان‌ها',
    footnote: 'با زدن این دکمه، پنجرهٔ اجازهٔ اندروید باز می‌شود.',
  },
  settings: {
    eyebrow: 'تنظیمات',
    title: 'اعلان‌ها خاموشه',
    body: 'اندروید دیگه این پنجره رو نشون نمی‌ده. از تنظیمات، اعلان‌های پاندرابات رو روشن کن.',
    hint: 'تنظیمات گوشی ← برنامه‌ها ← پاندرابات ← اعلان‌ها',
    primary: 'باز کردن تنظیمات',
    footnote: 'این شیت هم هر بار باز شدن اپ می‌آید تا روشنش کنی.',
  },
} as const

interface NotificationPermissionSheetProps {
  /** Wait until Home has finished loading before sliding the sheet in. */
  ready: boolean
}

/**
 * Post-load notification permission bottom sheet for Android 13+ app launches.
 *
 * Shown on Home (after login and profile completion) whenever the launcher URL
 * carried `?notif=dialog` or `?notif=settings`. Its primary button is a real
 * `<a href="pandra://notifications">` so Chrome hands the custom scheme to
 * `NotificationPermissionActivity` on the user's tap, which requests native
 * `POST_NOTIFICATIONS` (or opens the app's notification settings) and returns
 * straight to Home.
 */
export function NotificationPermissionSheet({ ready }: NotificationPermissionSheetProps) {
  const [mode] = useState<NotificationPromptMode | null>(() => getPendingNotificationPrompt())
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (!ready || !mode || !getPendingNotificationPrompt()) return
    const timer = window.setTimeout(() => setOpen(true), REVEAL_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [ready, mode])

  if (!mode) return null

  const isSettings = mode === 'settings'
  const copy = isSettings ? COPY.settings : COPY.dialog

  function handleDismiss() {
    dismissNotificationPrompt()
    setOpen(false)
  }

  function handlePrimaryClick() {
    // Do not preventDefault: Chrome requires the anchor navigation itself to
    // run inside the user gesture to hand `pandra://notifications` to the app.
    dismissNotificationPrompt()
    setOpen(false)
  }

  return (
    <Drawer
      anchor="bottom"
      open={open}
      onClose={handleDismiss}
      slotProps={{
        paper: {
          role: 'dialog',
          'aria-labelledby': 'notif-permission-title',
          sx: {
            maxWidth: 430,
            mx: 'auto',
            borderTopLeftRadius: '24px',
            borderTopRightRadius: '24px',
            px: '20px',
            pt: '10px',
            pb: 'calc(14px + env(safe-area-inset-bottom, 0px))',
            bgcolor: tokens.bg,
          },
        },
      }}
    >
      <Box
        aria-hidden="true"
        sx={{
          width: 38,
          height: 4,
          borderRadius: '99px',
          bgcolor: tokens.border,
          mx: 'auto',
          mb: '14px',
        }}
      />

      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center' }}>
        <Box sx={{ position: 'relative', width: 84, height: 84, mb: '10px', display: 'grid', placeItems: 'center' }}>
          <Box
            sx={{
              width: 78,
              height: 78,
              borderRadius: '9999px',
              bgcolor: tokens.accentPale,
              boxShadow: `0 0 0 6px ${tokens.accentSoft}`,
              display: 'grid',
              placeItems: 'center',
            }}
          >
            <Box
              component="img"
              src={pandaReading}
              alt=""
              sx={{ width: 62, height: 62, objectFit: 'contain' }}
            />
          </Box>
          <Box
            aria-hidden="true"
            sx={{
              position: 'absolute',
              bottom: 2,
              insetInlineEnd: 2,
              width: 28,
              height: 28,
              borderRadius: '9999px',
              bgcolor: isSettings ? tokens.muted : tokens.accentStrong,
              color: tokens.accentOn,
              border: `2px solid ${tokens.bg}`,
              display: 'grid',
              placeItems: 'center',
            }}
          >
            <AppIcon
              name={isSettings ? 'settings' : 'bell'}
              sx={{ '& svg': { width: 14, height: 14 } }}
            />
          </Box>
        </Box>

        <Box
          sx={{
            mb: '10px',
            px: '10px',
            py: '4px',
            borderRadius: '9999px',
            bgcolor: tokens.accentPale,
            color: tokens.accentStrong,
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            fontSize: 11,
            fontWeight: 700,
          }}
        >
          <AppIcon
            name={isSettings ? 'settings' : 'bell'}
            sx={{ '& svg': { width: 14, height: 14 } }}
          />
          {copy.eyebrow}
        </Box>

        <Typography
          id="notif-permission-title"
          component="h2"
          sx={{ m: 0, fontSize: 19, fontWeight: 800, lineHeight: '28px', color: tokens.fg }}
        >
          {copy.title}
        </Typography>

        <Typography sx={{ mt: '6px', mb: '12px', fontSize: 12.5, lineHeight: 1.7, color: tokens.muted }}>
          {copy.body}
        </Typography>

        {!isSettings ? (
          <Box sx={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: '6px', mb: '14px' }}>
            {['درس آماده شد', 'نقشهٔ راه جدید'].map((label) => (
              <Box
                key={label}
                sx={{
                  px: '10px',
                  py: '6px',
                  borderRadius: '9999px',
                  bgcolor: tokens.accentSoft,
                  color: tokens.accentStrong,
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '5px',
                  fontSize: 11,
                  fontWeight: 700,
                }}
              >
                <AppIcon name="check" sx={{ '& svg': { width: 12, height: 12 } }} />
                {label}
              </Box>
            ))}
          </Box>
        ) : (
          <Box
            sx={{
              width: '100%',
              mb: '14px',
              px: '12px',
              py: '8px',
              borderRadius: `${tokens.radiusSm}px`,
              bgcolor: tokens.surfaceSunk,
              border: `1px solid ${tokens.border}`,
              color: tokens.muted,
              fontSize: 11,
              lineHeight: 1.6,
            }}
          >
            {COPY.settings.hint}
          </Box>
        )}
      </Box>

      <Box sx={{ display: 'grid', gap: '8px' }}>
        <PrimaryButton
          href={NOTIFICATION_PERMISSION_URL}
          onClick={handlePrimaryClick}
          startIcon={
            <AppIcon
              name={isSettings ? 'settings' : 'bell'}
              sx={{ '& svg': { width: 18, height: 18 } }}
            />
          }
        >
          {copy.primary}
        </PrimaryButton>
        <SecondaryButton onClick={handleDismiss}>بعداً</SecondaryButton>
      </Box>

      <Typography
        sx={{
          mt: '8px',
          textAlign: 'center',
          fontSize: 10,
          lineHeight: 1.6,
          color: tokens.faint,
        }}
      >
        {copy.footnote}
      </Typography>
    </Drawer>
  )
}
