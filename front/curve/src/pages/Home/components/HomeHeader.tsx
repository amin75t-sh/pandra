import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, iconSize } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import pandaAvatar from '../../../assets/mascot/panda-avatar.webp'
import pandaCoin from '../../../assets/panda-coin.png'

/**
 * Home's hero header — dark-primary rounded bar: notifications bell,
 * centered page title, and a persistent "open the tutor chat" pill. Scoped
 * to Home (not the shared AppLayout chrome) since only this screen's mockup
 * confirms the treatment.
 */
export function HomeHeader() {
  const nav = useNavigate()
  return (
    <Box
      component="header"
      sx={{
        display: 'grid',
        gridTemplateColumns: '96px minmax(0, 1fr) 96px',
        alignItems: 'center',
        gap: '4px',
        height: 48,
        mx: '-16px',
        mt: '-20px',
        borderEndStartRadius: `${tokens.radiusXs}px`,
        borderEndEndRadius: `${tokens.radiusXs}px`,
        backgroundColor: tokens.primary2,
        px: '16px',
        mb: '12px',
      }}
    >
      <Box
        component="button"
        type="button"
        onClick={() => nav('/app/tutor')}
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: '6px',
          border: '1px solid rgba(255,255,255,0.3)',
          borderRadius: '8px',
          backgroundColor: 'transparent',
          color: tokens.accentOn,
          height: 32,
          px: '5px',
          cursor: 'pointer',
          '&:active': { backgroundColor: 'rgba(255,255,255,0.12)' },
        }}
      >
        <Typography component="span" sx={{ fontSize: 11, fontWeight: 700 }}>
          پاندرابات
        </Typography>
        <Box
          component="img"
          src={pandaAvatar}
          alt=""
          sx={{ width: 22, height: 22, borderRadius: '50%', objectFit: 'cover' }}
        />
      </Box>

      <Typography component="h1" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.accentOn, textAlign: 'center' }}>
        خانه
      </Typography>

      <Box dir="ltr" sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <Box component="button" type="button" aria-label="اعلان‌ها" onClick={() => nav('/notifications')} sx={{ width: 32, height: 32, display: 'grid', placeItems: 'center', borderRadius: '10px', border: 0, bgcolor: 'transparent', color: tokens.accentOn, cursor: 'pointer' }}>
          <AppIcon name="bell" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
        </Box>
        <Box component="img" src={pandaCoin} alt="سکه‌های پاندرابات" sx={{ width: 22, height: 22, borderRadius: '50%', objectFit: 'cover', flex: 'none' }} />
      </Box>
    </Box>
  )
}
