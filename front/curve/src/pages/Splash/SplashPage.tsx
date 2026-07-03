import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { Mascot } from './components/Mascot'
import { PrimaryButton } from '../../shared/components/PrimaryButton'

/** Welcome screen (خوش‌آمد) — both CTAs begin the phone/OTP flow. */
export function SplashPage() {
  const nav = useNavigate()
  return (
    <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'space-between', p: 3, pt: 4 }}>
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2.5, mt: 5 }}>
        <Mascot size={150} />
        <Box sx={{ textAlign: 'center', display: 'flex', flexDirection: 'column', gap: 1.5 }}>
          <Typography variant="h1" sx={{ fontSize: 28, fontWeight: 500 }}>
            بیا با هم یاد بگیریم!
          </Typography>
          <Typography sx={{ color: 'text.secondary', maxWidth: 280 }}>
            هر روز چند دقیقه تمرین، پیشرفت واقعی در درس‌ها. سرگرم‌کننده و رایگان.
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', gap: '7px', mt: 0.5 }}>
          {[0, 1, 2].map((i) => (
            <Box
              key={i}
              sx={{ width: i === 0 ? 20 : 8, height: 8, borderRadius: 8, bgcolor: i === 0 ? 'primary.main' : 'grey.300' }}
            />
          ))}
        </Box>
      </Box>

      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
        <PrimaryButton onClick={() => nav('/phone')}>شروع کنید</PrimaryButton>
        <PrimaryButton variant="outlined" onClick={() => nav('/phone')}>
          قبلاً حساب دارم
        </PrimaryButton>
      </Box>
    </Box>
  )
}
