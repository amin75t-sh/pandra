import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { tokens } from '../../theme/tokens'

const SECTIONS = [
  {
    title: 'استفاده از پاندرابات',
    body: 'با استفاده از پاندرابات، می‌پذیرید که از اپلیکیشن فقط برای یادگیری شخصی استفاده کنید و امتیاز و روند پیشرفت هرکس متعلق به همان حساب کاربری است.',
  },
  {
    title: 'حریم خصوصی',
    body: 'اطلاعات یادگیری شما (پیشرفت، آزمون‌ها، جلسات تمرکز) فقط برای شخصی‌سازی مسیر یادگیری‌تان استفاده می‌شود. اشتراک‌گذاری پیشرفت با دیگران اختیاری است و از تنظیمات قابل تغییر است.',
  },
  {
    title: 'تغییرات',
    body: 'این قوانین ممکن است در نسخه‌های بعدی به‌روزرسانی شود؛ در صورت تغییرات مهم از داخل اپ مطلع خواهید شد.',
  },
] as const

export function LegalPage() {
  const nav = useNavigate()
  useDocumentTitle('قوانین و حریم خصوصی')

  return (
    <Box className="ta-legal-page">
      <BackHeader title="قوانین و حریم خصوصی" onBack={() => nav('/app/profile/settings')} />

      <Typography sx={{ mb: '12px', color: tokens.faint, fontSize: 10.5 }}>
        این متن نسخهٔ اولیه است و جایگزین بررسی حقوقی رسمی نیست.
      </Typography>

      <Box sx={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {SECTIONS.map((section) => (
          <Card key={section.title} p="14px">
            <Typography component="h2" sx={{ mb: '6px', fontSize: 13, fontWeight: 700, color: tokens.fg }}>
              {section.title}
            </Typography>
            <Typography sx={{ fontSize: 12, lineHeight: 2, color: tokens.muted }}>
              {section.body}
            </Typography>
          </Card>
        ))}
      </Box>
    </Box>
  )
}
