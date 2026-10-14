import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { useBambooBalance } from '../hooks/useBambooBalance'
import bambooIcon from '../../assets/bamboo.svg'

/**
 * The header's money: the learner's bamboo balance, opening plans and packs.
 * Points (XP) are not money and live on the profile, so the header no longer
 * shows a coin. Renders nothing until the balance is known.
 */
export function BambooChip() {
  const nav = useNavigate()
  const balance = useBambooBalance()
  if (balance == null) return null
  return (
    <Box
      component="button"
      type="button"
      aria-label={`موجودی بامبو: ${toFa(balance)}. خرید بامبو`}
      onClick={() => nav('/app/plans')}
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: '4px',
        height: 30,
        px: '8px',
        border: 0,
        borderRadius: '10px',
        bgcolor: 'rgba(255,255,255,0.14)',
        color: tokens.accentOn,
        fontFamily: 'inherit',
        cursor: 'pointer',
        '&:focus-visible': { outline: `2px solid ${tokens.accentOn}`, outlineOffset: 2 },
      }}
    >
      <Box component="img" src={bambooIcon} alt="" sx={{ width: 18, height: 18, flex: 'none' }} />
      <Typography component="span" sx={{ fontSize: 12, fontWeight: 700 }}>{toFa(balance)}</Typography>
    </Box>
  )
}
