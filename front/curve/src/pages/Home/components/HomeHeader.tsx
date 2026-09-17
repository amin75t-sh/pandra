import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, iconSize } from '../../../theme/tokens'
import { APP_INLINE_GUTTER } from '../../../theme/layout'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { useUserProgress } from '../../../shared/context/ProgressProvider'
import { toFa } from '../../../utils/faDigits'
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
  const { progress } = useUserProgress()
  const totalXp = progress?.totalXp ?? 0
  return (
    <Box
      component="header"
      sx={{
        display: 'grid',
        gridTemplateColumns: '96px minmax(0, 1fr) 96px',
        alignItems: 'center',
        gap: '4px',
        height: 60,
        // Sticky (not fixed): it keeps its normal-flow slot — including the
        // negative margins that bleed it to the column's edges — and only
        // clamps to the viewport top once scrolled past. `AppLayout`'s
        // scroll container is the document itself, so `top: 0` pins it to
        // the true viewport top, same as the negative `mt` already does
        // before any scrolling happens.
        position: 'sticky',
        top: 0,
        zIndex: 10,
        mx: `calc(-1 * ${APP_INLINE_GUTTER})`,
        mt: '-20px',
        borderEndStartRadius: `${tokens.radiusXs}px`,
        borderEndEndRadius: `${tokens.radiusXs}px`,
        backgroundColor: tokens.primary2,
        px: APP_INLINE_GUTTER,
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
          gap: '2px',
          border: '1px solid white',
          borderRadius: '8px',
          backgroundColor: 'transparent',
          color: tokens.accentOn,
          height: 40,
          width:89,
          px: '1.5px',
          cursor: 'pointer',
          '&:active': { backgroundColor: 'rgba(255,255,255,0.12)' },
        }}
      >
       
        <Box
          component="img"
          src={pandaAvatar}
          alt=""
          sx={{ width: 24, height: 24, objectFit: 'contain' }}
        />
         <Typography component="span" sx={{ fontSize: 13, fontWeight: 500 }}>
          پاندرابات
        </Typography>
      </Box>

      <Typography component="h1" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.accentOn, textAlign: 'center' }}>
        خانه
      </Typography>

      <Box dir="ltr" sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <Box component="button" type="button" aria-label="اعلان‌ها" onClick={() => nav('/notifications')} sx={{ width: 32, height: 32, display: 'grid', placeItems: 'center', borderRadius: '10px', border: 0, bgcolor: 'transparent', color: tokens.accentOn, cursor: 'pointer' }}>
          <AppIcon name="bell" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
          <Box component="img" src={pandaCoin} alt="" sx={{ width: 22, height: 22, borderRadius: '50%', objectFit: 'cover', flex: 'none' }} />
          <Typography component="span" aria-label={`${toFa(totalXp)} امتیاز`} sx={{ fontSize: 12, fontWeight: 700, color: tokens.accentOn }}>
            {toFa(totalXp)}
          </Typography>
        </Box>
      </Box>
    </Box>
  )
}
