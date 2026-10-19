import { useCallback } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { billingApi } from '../../../shared/api/billingApi'
import { useAsync } from '../../../shared/hooks/useAsync'
import bambooIcon from '../../../assets/bamboo.svg'
import { bambooBreakdownLines, formatBamboo, planExpiryLabel, tutorAllowanceLine, TUTOR_MESSAGE_FEATURE_KEY } from '../../../shared/api/billingMappers'

/**
 * «پلن من» — the learner's standing in one card on the profile: plan and
 * expiry, how many questions are left today, the bamboo balance, and the
 * way to upgrade or buy more. Renders nothing until `GET /billing/me` answers
 * (or if it fails): it is a summary, not the page's purpose.
 */
export function PlanCard() {
  const nav = useNavigate()
  const res = useAsync(useCallback(() => billingApi.getMe(), []), {
    fallbackMessage: 'دریافت وضعیت پلن ناموفق بود.',
  })
  if (!res.data) return null

  const { plan, features, credits } = res.data
  const expiry = planExpiryLabel(plan.ends_at)
  // A plan with no end date is the free tier (paid plans always expire).
  const free = !plan.ends_at
  const allowance = tutorAllowanceLine(features[TUTOR_MESSAGE_FEATURE_KEY])
  const balance = credits?.balance ?? 0
  const breakdown = bambooBreakdownLines(credits)
  const nextTopUp = planExpiryLabel(plan.next_top_up_at ?? null)
  // A paid plan from before bamboo plans: its bamboo is not the plan's.
  const legacy = !free && plan.period_credits == null

  return (
    <Box
      sx={{
        mt: '12px',
        p: '14px',
        borderRadius: '16px',
        border: `1px solid ${tokens.primaryLow}`,
        bgcolor: tokens.surface,
        display: 'grid',
        gap: '10px',
        textAlign: 'start',
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <AppIcon name="medal" sx={{ color: tokens.accent, '& svg': { width: 18, height: 18 } }} />
        <Typography component="h2" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg, flex: 1 }}>
          پلن من: {plan.title_fa}
        </Typography>
        {expiry && (
          <Typography component="span" sx={{ fontSize: 11, color: tokens.faint }}>تا {expiry}</Typography>
        )}
      </Box>

      {allowance && (
        <Typography sx={{ m: 0, fontSize: 12.5, color: tokens.fg, lineHeight: 1.8 }}>{allowance}</Typography>
      )}

      <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
        <Box component="img" src={bambooIcon} alt="" sx={{ width: 16, height: 16 }} />
        <Typography sx={{ m: 0, fontSize: 12.5, color: tokens.fg }}>
          موجودی بامبو: <b>{formatBamboo(balance)}</b>
        </Typography>
      </Box>

      {breakdown.length > 0 && (
        <Box component="ul" sx={{ m: 0, p: 0, listStyle: 'none', display: 'grid', gap: '2px' }}>
          {breakdown.map((line) => (
            <Typography key={line} component="li" sx={{ fontSize: 11.5, color: tokens.muted, lineHeight: 1.8 }}>{line}</Typography>
          ))}
        </Box>
      )}
      {legacy && breakdown.length > 0 && (
        <Typography sx={{ m: 0, fontSize: 11.5, color: tokens.muted, lineHeight: 1.8 }}>
          این بامبو بعد از پایان اشتراک فعلی‌ات قابل استفاده است.
        </Typography>
      )}
      {nextTopUp && (
        <Typography sx={{ m: 0, fontSize: 11.5, color: tokens.muted }}>شارژ رایگان بعدی: {nextTopUp}</Typography>
      )}

      <Box
        component="button"
        type="button"
        onClick={() => nav('/app/plans')}
        sx={{
          height: 38,
          border: 0,
          borderRadius: '12px',
          bgcolor: free ? tokens.tealDark : tokens.aquaSoft,
          color: free ? tokens.accentOn : tokens.accent,
          fontFamily: 'inherit',
          fontSize: 12.5,
          fontWeight: 800,
          cursor: 'pointer',
          '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
        }}
      >
        {free ? 'ارتقا به حرفه‌ای یا خرید بامبو' : 'پلن‌ها و خرید بامبو'}
      </Box>
    </Box>
  )
}
