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
import { SettingsList } from './components/SettingsList'
import { ThemeSettingButton } from './components/ThemeSettingButton'
import { tokens } from '../../theme/tokens'

export function SettingsPage() {
  const nav = useNavigate()
  const { logout } = useAuth()
  useDocumentTitle('تنظیمات')

  const links: Array<{ icon: IconName; label: string; hint?: string; onClick: () => void }> = [
    { icon: 'profile', label: 'حساب کاربری', hint: 'اطلاعات شخصی و تحصیلی', onClick: () => nav('/app/profile') },
    { icon: 'bell', label: 'نوتیفیکیشن', hint: 'مدیریت یادآوری‌ها', onClick: () => nav('/notifications') },
    { icon: 'chat', label: 'پشتیبانی', hint: 'گفتگو با پشتیبانی', onClick: () => nav('/app/profile/support') },
    { icon: 'shield', label: 'قوانین و حریم خصوصی', onClick: () => nav('/app/profile/legal') },
    { icon: 'robot', label: 'درباره پاندرابات', onClick: () => nav('/app/profile/about') },
  ]
  const settingsRes = useAsync(useCallback(() => getSettings(), []), {
    fallbackMessage: 'دریافت تنظیمات ناموفق بود.',
  })

  return (
    <Box className="ta-settings-page">
      <BackHeader title="تنظیمات" onBack={() => nav('/app/profile')} />

      <Typography sx={{ mb: '8px', color: tokens.muted, fontSize: 12 }}>تنظیمات حساب</Typography>
      <Card p={0} sx={{ mb: '16px', overflow: 'hidden', borderRadius: '12px' }}>
        {links.map((item, index) => (
          <Box
            key={item.label}
            component="button"
            type="button"
            onClick={item.onClick}
            sx={{
              width: '100%',
              minHeight: 58,
              display: 'grid',
              gridTemplateColumns: '24px 1fr 20px',
              alignItems: 'center',
              gap: '10px',
              px: '14px',
              border: 0,
              borderBottom: index < links.length - 1 ? `1px solid ${tokens.border}` : 0,
              bgcolor: 'transparent',
              color: tokens.fg,
              fontFamily: 'inherit',
              textAlign: 'start',
              cursor: 'pointer',
            }}
          >
            <AppIcon name={item.icon} sx={{ color: tokens.primary1, '& svg': { width: 20, height: 20 } }} />
            <Box>
              <Typography component="strong" sx={{ display: 'block', fontSize: 13, fontWeight: 700 }}>{item.label}</Typography>
              {item.hint && <Typography component="span" sx={{ color: tokens.faint, fontSize: 10.5 }}>{item.hint}</Typography>}
            </Box>
            <AppIcon name="chevron" sx={{ color: tokens.faint, transform: 'rotate(180deg)', '& svg': { width: 16, height: 16 } }} />
          </Box>
        ))}
      </Card>

      <Typography sx={{ mb: '8px', color: tokens.muted, fontSize: 12 }}>ظاهر برنامه</Typography>
      <ThemeSettingButton />

      <Typography sx={{ mb: '8px', color: tokens.muted, fontSize: 12 }}>شخصی‌سازی یادگیری</Typography>
      {settingsRes.error ? (
        <ErrorState message={settingsRes.error} onRetry={() => void settingsRes.reload()} />
      ) : settingsRes.data ? (
        <SettingsList settings={settingsRes.data} onChange={(next: AppSettings) => settingsRes.setData(next)} />
      ) : (
        <Box sx={{ display: 'grid', placeItems: 'center', p: 4 }}><CircularProgress size={24} /></Box>
      )}

      <Typography sx={{ mt: '20px', mb: '8px', color: tokens.error, fontSize: 12 }}>منطقه خطر</Typography>
      <Box
        component="button"
        type="button"
        onClick={() => {
          logout()
          nav('/phone', { replace: true })
        }}
        sx={{
          width: '100%',
          height: 42,
          border: `1px solid ${tokens.errorBorder}`,
          borderRadius: '10px',
          bgcolor: tokens.errorPale,
          color: tokens.error,
          fontFamily: 'inherit',
          fontSize: 13,
          fontWeight: 700,
          cursor: 'pointer',
        }}
      >
        خروج از حساب
      </Box>
    </Box>
  )
}
