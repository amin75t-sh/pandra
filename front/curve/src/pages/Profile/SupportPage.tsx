import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { tokens } from '../../theme/tokens'

const CHANNELS = [
  { icon: 'chat', label: 'تلگرام پشتیبانی', value: '@panderabot_support' },
  { icon: 'send', label: 'ایمیل', value: 'support@panderabot.app' },
] as const

export function SupportPage() {
  const nav = useNavigate()
  useDocumentTitle('پشتیبانی')

  return (
    <Box className="ta-support-page">
      <BackHeader title="پشتیبانی" onBack={() => nav('/app/profile/settings')} />

      <Typography sx={{ mb: '12px', color: tokens.muted, fontSize: 12.5, lineHeight: 2 }}>
        سوالی دارید یا با مشکلی برخورد کردید؟ از یکی از راه‌های زیر با ما در تماس باشید.
      </Typography>

      <Card p={0} sx={{ overflow: 'hidden', borderRadius: '12px' }}>
        {CHANNELS.map((channel, index) => (
          <Box
            key={channel.label}
            sx={{
              display: 'grid',
              gridTemplateColumns: '24px 1fr',
              alignItems: 'center',
              gap: '10px',
              px: '14px',
              minHeight: 58,
              borderBottom: index < CHANNELS.length - 1 ? `1px solid ${tokens.border}` : 0,
            }}
          >
            <AppIcon name={channel.icon} sx={{ color: tokens.primary1, '& svg': { width: 20, height: 20 } }} />
            <Box>
              <Typography component="strong" sx={{ display: 'block', fontSize: 13, fontWeight: 700 }}>{channel.label}</Typography>
              <Typography component="span" dir="ltr" sx={{ display: 'block', textAlign: 'start', color: tokens.faint, fontSize: 11 }}>
                {channel.value}
              </Typography>
            </Box>
          </Box>
        ))}
      </Card>
    </Box>
  )
}
