import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import pandaAvatar from '../../../assets/mascot/panda-avatar.webp'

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
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: '8px',
        borderRadius: `${tokens.radiusLg}px`,
        backgroundColor: tokens.primary1,
        px: '10px',
        py: '10px',
        mb: '14px',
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
          borderRadius: '99px',
          backgroundColor: 'transparent',
          color: '#ffffff',
          px: '5px',
          py: '5px',
          cursor: 'pointer',
          '&:active': { backgroundColor: 'rgba(255,255,255,0.12)' },
        }}
      >
        <Typography component="span" sx={{ fontSize: 11.5, fontWeight: 700, pr: '4px' }}>
          پاندرابات
        </Typography>
        <Box
          component="img"
          src={pandaAvatar}
          alt=""
          sx={{ width: 26, height: 26, borderRadius: '50%', objectFit: 'cover' }}
        />
      </Box>

      <Typography component="h1" sx={{ m: 0, fontSize: 15, fontWeight: 700, color: '#ffffff' }}>
        خانه
      </Typography>

      <Box
        component="button"
        type="button"
        aria-label="اعلان‌ها"
        onClick={() => nav('/notifications')}
        sx={{
          width: 40,
          height: 40,
          display: 'grid',
          placeItems: 'center',
          borderRadius: '13px',
          border: 0,
          backgroundColor: 'rgba(255,255,255,0.12)',
          color: '#ffffff',
          cursor: 'pointer',
          '&:active': { backgroundColor: 'rgba(255,255,255,0.2)' },
        }}
      >
        <AppIcon name="bell" sx={{ '& svg': { width: 18, height: 18 } }} />
      </Box>
    </Box>
  )
}
