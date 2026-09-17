import type { KeyboardEvent } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, radii } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { toFa } from '../../../utils/faDigits'
import pandaCoin from '../../../assets/panda-coin.png'

/** Flat reward for finishing the daily challenge (xp_config.XP_VALUES["daily_challenge_completed"]). */
const DAILY_CHALLENGE_REWARD = 40

/** Entry point to /app/daily-challenge. The page itself decides what to show
 * (ready / already completed / not generated yet) — this card is just the
 * doorway, so it never needs its own data fetch. */
export function DailyChallengeCard() {
  const nav = useNavigate()
  const go = () => nav('/app/daily-challenge')

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go() }
  }

  return (
    <Box
      role="button"
      tabIndex={0}
      onClick={go}
      onKeyDown={onKeyDown}
      className="ta-card ta-daily-challenge-card"
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: '12px',
        p: '12px',
        mb: '16px',
        backgroundColor: tokens.surface,
        border: `1px solid ${tokens.border}`,
        borderRadius: `${radii.md}px`,
        cursor: 'pointer',
        outline: 'none',
        '&:focus-visible': { boxShadow: `inset 0 0 0 2px ${tokens.accent}` },
      }}
    >
      <Box sx={{ width: 40, height: 40, borderRadius: '12px', backgroundColor: tokens.aquaSoft, display: 'grid', placeItems: 'center', flex: 'none', color: tokens.accent }}>
        <AppIcon name="flame" sx={{ '& svg': { width: 20, height: 20 } }} />
      </Box>

      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 13.5, fontWeight: 700, color: tokens.fg }}>
          چالش امروز
        </Typography>
        <Typography sx={{ fontSize: 11.5, color: tokens.muted, mt: '2px' }}>
          سه سؤال کوتاه، یک مرور سریع
        </Typography>
      </Box>

      <Box sx={{ display: 'flex', alignItems: 'center', gap: '4px', flex: 'none' }}>
        <Typography component="span" sx={{ color: tokens.accent, fontSize: 12, fontWeight: 700 }}>
          {toFa(DAILY_CHALLENGE_REWARD)}
        </Typography>
        <Box component="img" src={pandaCoin} alt="" sx={{ width: 20, height: 20, borderRadius: '50%', objectFit: 'cover' }} />
      </Box>

      <Box sx={{ width: 20, height: 20, display: 'grid', placeItems: 'center', color: tokens.accent, flex: 'none' }}>
        <AppIcon name="chevron" sx={{ '& svg': { width: 14, height: 14 } }} />
      </Box>
    </Box>
  )
}
