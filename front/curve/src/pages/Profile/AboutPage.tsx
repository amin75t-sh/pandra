import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { tokens } from '../../theme/tokens'
import pandaAvatar from '../../assets/mascot/panda-avatar.webp'

export function AboutPage() {
  const nav = useNavigate()
  useDocumentTitle('درباره پاندرابات')

  return (
    <Box className="ta-about-page">
      <BackHeader title="درباره پاندرابات" onBack={() => nav('/app/profile/settings')} />

      <Box sx={{ display: 'grid', placeItems: 'center', mb: '16px' }}>
        <Box component="img" src={pandaAvatar} alt="" sx={{ width: 72, height: 72, borderRadius: '50%', objectFit: 'cover' }} />
      </Box>

      <Card p="14px">
        <Typography sx={{ fontSize: 12.5, lineHeight: 2, color: tokens.muted }}>
          پاندرابات همراه یادگیری شماست: مسیرهای یادگیری شخصی‌سازی‌شده، آزمون‌های تطبیقی و یک دستیار هوشمند برای پاسخ به سوالات درسی، همراه با امتیاز و دستاورد برای هر قدمی که برمی‌دارید.
        </Typography>
      </Card>
    </Box>
  )
}
