import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'

/**
 * «دعوت دوستان» — the profile's pitch for the referral programme. Static copy
 * only (no fetch): the code and the invitee list live on the invite page.
 */
export function InviteCard() {
  const nav = useNavigate()
  return (
    <Box
      sx={{
        mt: '12px',
        p: '14px',
        borderRadius: '16px',
        background: `linear-gradient(135deg, ${tokens.accent}, ${tokens.tealDark})`,
        color: tokens.accentOn,
        display: 'grid',
        gap: '8px',
        textAlign: 'start',
      }}
    >
      <Typography component="h2" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: 'inherit' }}>
        🎁 هم‌کلاسی‌هات رو بیار پاندرابات
      </Typography>
      <Typography sx={{ m: 0, fontSize: 12.5, lineHeight: 1.9, color: 'inherit' }}>
        دوستت که با کد تو بیاد و به سطح ۲ برسه، هر دوتون ۳۰ بامبو می‌گیرین. اگه اشتراک بخره، ۵۰ بامبوی دیگه هم مال توئه.
      </Typography>
      <Box
        component="button"
        type="button"
        onClick={() => nav('/app/profile/invite')}
        sx={{
          height: 38,
          border: 0,
          borderRadius: '12px',
          bgcolor: tokens.surface,
          color: tokens.accent,
          fontFamily: 'inherit',
          fontSize: 12.5,
          fontWeight: 800,
          cursor: 'pointer',
          '&:focus-visible': { outline: `2px solid ${tokens.accentOn}`, outlineOffset: 2 },
        }}
      >
        دعوت دوستان
      </Box>
    </Box>
  )
}
