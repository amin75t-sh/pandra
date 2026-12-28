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
 *
 * `tone="dark"` sits on the dark-primary headers (AppHeader, BackHeader);
 * `tone="light"` is the flat ghost chip on the tutor chat's light header.
 */
export function BambooChip({ tone = 'dark' }: { tone?: 'dark' | 'light' }) {
  const nav = useNavigate()
  const balance = useBambooBalance()
  if (balance == null) return null
  const light = tone === 'light'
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
        height: light ? 34 : 30,
        minWidth: light ? 67 : undefined,
        justifyContent: 'center',
        px: '8px',
        border: 0,
        borderRadius: light ? '13px' : '10px',
        bgcolor: light ? '#eef6ee' : 'rgba(255,255,255,0.14)',
        color: light ? '#225844' : tokens.accentOn,
        fontFamily: 'inherit',
        fontWeight: light ? 600 : 700,
        cursor: 'pointer',
        flex: 'none',
        '&:hover': light ? { bgcolor: tokens.neutral4 } : undefined,
        '&:focus-visible': { outline: `2px solid ${light ? tokens.accent : tokens.accentOn}`, outlineOffset: 2 },
      }}
    >
      <Box component="img" src={bambooIcon} alt="" sx={{ width: light ? 20 : 18, height: light ? 20 : 18, flex: 'none' }} />
      <Typography component="span" sx={{ fontSize: light ? 14 : 12, fontWeight: light ? 730 : 700 }}>{toFa(balance)}</Typography>
    </Box>
  )
}

/** «۱ بامبو» pill: what something will cost, shown before it is spent. */
export function BambooPrice({ amount, label }: { amount: number; label?: string }) {
  return (
    <Box
      component="span"
      aria-label={`${label ? `${label}: ` : ''}${toFa(amount)} بامبو`}
      sx={{
        display: 'inline-flex', alignItems: 'center', gap: '4px',
        height: 24, px: '8px', borderRadius: '99px',
        border: `1px solid ${tokens.amberBorder}`, bgcolor: tokens.amberSoft, color: tokens.amberText,
        fontSize: 11, fontWeight: 700, whiteSpace: 'nowrap',
      }}
    >
      <Box component="img" src={bambooIcon} alt="" sx={{ width: 14, height: 14, flex: 'none' }} />
      {label ? `${label} · ` : ''}{toFa(amount)} بامبو
    </Box>
  )
}
