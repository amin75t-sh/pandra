import { Box, Typography } from '@mui/material'
import { AppHeader } from '../../shared/components/AppHeader'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { tokens } from '../../theme/tokens'
import competitionPanda from '../../assets/competition-panda.png'

/** Competition placeholder reproduced from the approved Figma screen. */
export function CompetitionPage() {
  useDocumentTitle('رقابت')

  return (
    <Box className="ta-competition-page" sx={{ minHeight: 'calc(100svh - 84px)' }}>
      <AppHeader title="رقابت" />
      <Box
        sx={{
          minHeight: 'calc(100svh - 180px)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'flex-start',
          textAlign: 'center',
          pt: '72px',
          pb: '52px',
        }}
      >
        <Box
          component="img"
          src={competitionPanda}
          alt="پاندا با جایزه"
          sx={{ width: 'min(78vw, 280px)', height: 250, objectFit: 'contain', mb: '4px' }}
        />
        <Typography component="h1" sx={{ m: 0, fontSize: 20, fontWeight: 900, color: tokens.fg }}>
          به زودی!
        </Typography>
        <Typography sx={{ mt: '10px', maxWidth: 320, color: tokens.faint, fontSize: 13, lineHeight: 2 }}>
          مطالعه کن، امتیاز جمع کن و از رقبا جلو بزن؛ اینجا تلاش‌هات فقط به نمره خوب ختم نمی‌شه، جایزه هم داره.
        </Typography>
      </Box>
    </Box>
  )
}
