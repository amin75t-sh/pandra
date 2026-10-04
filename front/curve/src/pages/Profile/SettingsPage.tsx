import { useCallback } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { AppIcon } from '../../shared/icons/AppIcon'
import type { IconName } from '../../shared/icons/AppIcon'
import { ErrorState } from '../../shared/components/ErrorState'
import { useAsync } from '../../shared/hooks/useAsync'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { getSettings } from '../../shared/api/accountApi'
import type { AppSettings } from '../../shared/api/accountApi'
import { AccountDetails } from './components/AccountDetails'
import { SettingsList } from './components/SettingsList'
import { tokens } from '../../theme/tokens'

/** Section title above a settings card — centred, dark, matches every card
 * (including the danger zone: only the button below it carries the red). */
function SectionTitle({ children }: { children: string }) {
  return (
    <Typography sx={{ mb: '8px', textAlign: 'center', fontSize: 15, fontWeight: 500, lineHeight: '23px', color: tokens.fg }}>
      {children}
    </Typography>
  )
}

/** One pill-shaped settings row: label + a filled circular icon badge. No
 * chevron, no subtitle — the row itself is the whole affordance. */
function SettingsRow({ icon, label, onClick }: { icon: IconName; label: string; onClick: () => void }) {
  return (
    <Box
      component="button"
      type="button"
      onClick={onClick}
      sx={{
        width: '100%',
        height: 54,
        display: 'flex',
        alignItems: 'center',
        // justifyContent: 'space-between',
        gap: '8px',
        px: '8px',
        border: `1px solid ${tokens.primaryLow}`,
        borderRadius: '9999px',
        bgcolor: tokens.surfaceRaised,
        color: tokens.muted,
        fontFamily: 'inherit',
        fontSize: 15,
        lineHeight: '20px',
        textAlign: 'center',
        cursor: 'pointer',
      }}
    >
      <Box sx={{ width: 36, height: 36, flex: 'none', display: 'grid', placeItems: 'center', borderRadius: '9999px', bgcolor: tokens.primary3 }}>
        <AppIcon name={icon} sx={{ color: tokens.accentOn, '& svg': { width: 20, height: 20 } }} />
      </Box>
      {label}
    </Box>
  )
}

export function SettingsPage() {
  const nav = useNavigate()
  const { logout } = useAuth()
  useDocumentTitle('تنظیمات')

  const links: Array<{ icon: IconName; label: string; onClick: () => void }> = [
    { icon: 'profile', label: 'حساب کاربری', onClick: () => nav('/app/profile') },
    { icon: 'bell', label: 'نوتیفیکیشن', onClick: () => nav('/notifications') },
    { icon: 'chat', label: 'پشتیبانی', onClick: () => nav('/app/profile/support') },
    { icon: 'shield', label: 'قوانین و حریم خصوصی', onClick: () => nav('/app/profile/legal') },
    { icon: 'robot', label: 'درباره پاندرابات', onClick: () => nav('/app/profile/about') },
  ]
  const settingsRes = useAsync(useCallback(() => getSettings(), []), {
    fallbackMessage: 'دریافت تنظیمات ناموفق بود.',
  })

  return (
    <Box className="ta-settings-page">
      <BackHeader title="تنظیمات" onBack={() => nav('/app/profile')} />

      <SectionTitle>اطلاعات حساب</SectionTitle>
      <AccountDetails />

      <SectionTitle>تنظیمات حساب</SectionTitle>
      <Card
        p="12px"
        surface="transparent"
        sx={{ mb: '20px', display: 'flex', flexDirection: 'column', gap: '8px', border: `1px solid ${tokens.neutral3}`, borderRadius: '8px' }}
      >
        {links.map((item) => (
          <SettingsRow key={item.label} icon={item.icon} label={item.label} onClick={item.onClick} />
        ))}
      </Card>

      <SectionTitle>شخصی‌سازی یادگیری</SectionTitle>
      {settingsRes.error ? (
        <ErrorState message={settingsRes.error} onRetry={() => void settingsRes.reload()} />
      ) : settingsRes.data ? (
        <SettingsList settings={settingsRes.data} onChange={(next: AppSettings) => settingsRes.setData(next)} />
      ) : (
        <Box sx={{ display: 'grid', placeItems: 'center', p: 4 }}><CircularProgress size={24} /></Box>
      )}

      <Box sx={{ mt: '20px' }}>
        {/* <SectionTitle>منطقه خطر</SectionTitle> */}
        <Box
          component="button"
          type="button"
          onClick={() => {
            logout()
            nav('/phone', { replace: true })
          }}
          sx={{
            width: '100%',
            height: 36,
            border: `1px solid ${tokens.errorLight}`,
            borderRadius: '9999px',
            bgcolor: 'transparent',
            color: tokens.error,
            fontFamily: 'inherit',
            fontSize: 12,
            lineHeight: '19px',
            cursor: 'pointer',
          }}
        >
          خروج از حساب
        </Box>
      </Box>
    </Box>
  )
}
