import { useEffect, useState } from 'react'
import { Box, CircularProgress, Drawer, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { billingApi } from '../../../shared/api/billingApi'
import {
  formatBamboo,
  ROADMAP_GENERATE_FEATURE_KEY,
  spendCheck,
  type SpendCheck,
} from '../../../shared/api/billingMappers'
import { PrimaryButton, SecondaryButton } from '../../../shared/components/Buttons'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { toFa } from '../../../utils/faDigits'
import { tokens } from '../../../theme/tokens'
import bambooIcon from '../../../assets/bamboo.svg'

interface Props {
  open: boolean
  /** The suggested roadmap's topic, as the card shows it. */
  title: string
  /** True while the accept request is in flight. */
  busy: boolean
  onClose: () => void
  onConfirm: () => void
}

/**
 * Asks before a roadmap is built: what it costs, what the learner has, and
 * a yes/no. Nothing is spent until «بساز» here — the card's «بله، بساز» only
 * opens this sheet. The price is read fresh from `/billing/me` every time the
 * sheet opens, so it is never a stale number from earlier in the chat.
 */
export function RoadmapCostSheet({ open, title, busy, onClose, onConfirm }: Props) {
  const nav = useNavigate()
  const [check, setCheck] = useState<SpendCheck | null>(null)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setCheck(null)
    billingApi.getMe()
      .then((me) => { if (!cancelled) setCheck(spendCheck(me, ROADMAP_GENERATE_FEATURE_KEY)) })
      .catch(() => { if (!cancelled) setCheck({ kind: 'unknown' }) })
    return () => { cancelled = true }
  }, [open])

  const blocked = check?.kind === 'locked'
    || (check?.kind === 'bamboo' && !check.enough)
    || (check?.kind === 'quota' && check.remaining === 0)

  function goPlans() {
    onClose()
    nav('/app/plans')
  }

  return (
    <Drawer
      anchor="bottom"
      open={open}
      onClose={busy ? undefined : onClose}
      slotProps={{
        paper: {
          role: 'dialog',
          'aria-labelledby': 'roadmap-cost-title',
          sx: {
            maxWidth: 430, mx: 'auto',
            borderTopLeftRadius: '24px', borderTopRightRadius: '24px',
            px: '20px', pt: '10px', pb: 'calc(16px + env(safe-area-inset-bottom, 0px))',
            bgcolor: tokens.bg,
          },
        },
      }}
    >
      <Box aria-hidden="true" sx={{ width: 40, height: 4, borderRadius: '99px', bgcolor: tokens.border, mx: 'auto', mb: '18px' }} />

      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center' }}>
        <Box sx={{
          width: 64, height: 64, mb: '12px', display: 'grid', placeItems: 'center', borderRadius: '9999px',
          bgcolor: tokens.accentPale, boxShadow: `0 0 0 8px ${tokens.accentSoft}`,
        }}>
          <Box component="img" src={bambooIcon} alt="" sx={{ width: 32, height: 32 }} />
        </Box>
        <Typography id="roadmap-cost-title" component="h2" sx={{ m: 0, fontSize: 17, fontWeight: 800, lineHeight: '28px', color: tokens.fg }}>
          ساخت نقشهٔ راه
        </Typography>
        <Box sx={{ mt: '4px', fontSize: 13, lineHeight: 1.9, color: tokens.muted }}>
          «<MarkdownText variant="inline" color="inherit" sx={{ fontSize: 'inherit' }}>{title}</MarkdownText>»
        </Box>
      </Box>

      <Box sx={{ mt: '16px', p: '4px 14px', borderRadius: `${tokens.radius}px`, border: `1px solid ${tokens.border}`, bgcolor: tokens.surface }}>
        {check === null ? (
          <Box sx={{ display: 'grid', placeItems: 'center', py: '18px' }}>
            <CircularProgress size={22} aria-label="در حال خواندن هزینه" />
          </Box>
        ) : (
          <CostBody check={check} />
        )}
      </Box>

      <Box sx={{ mt: '16px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
        {blocked ? (
          <PrimaryButton onClick={goPlans}>
            {check?.kind === 'bamboo' ? 'خرید بامبو' : 'دیدن پلن‌ها'}
          </PrimaryButton>
        ) : (
          <PrimaryButton onClick={onConfirm} disabled={check === null || busy}>
            {busy ? 'یک لحظه…' : check?.kind === 'bamboo' ? `بساز · ${formatBamboo(check.price)}` : 'بساز'}
          </PrimaryButton>
        )}
        <SecondaryButton onClick={onClose} disabled={busy}>
          {blocked ? 'بعداً' : 'نه، فعلاً نه'}
        </SecondaryButton>
      </Box>
    </Drawer>
  )
}

function CostBody({ check }: { check: SpendCheck }) {
  switch (check.kind) {
    case 'bamboo':
      return (
        <>
          <Row label="هزینهٔ ساخت" value={formatBamboo(check.price)} strong />
          <Row label="موجودی تو" value={formatBamboo(check.balance)} />
          {check.enough ? (
            <Row label="بعد از ساخت" value={formatBamboo(check.balance - check.price)} last />
          ) : (
            <Note tone="warn">
              {`${formatBamboo(check.price - check.balance)} کم داری. با خرید بامبو می‌تونی بسازیش.`}
            </Note>
          )}
          {check.enough && <Note>اگه ساخت ناموفق باشه، بامبوت برمی‌گرده.</Note>}
        </>
      )
    case 'quota':
      if (check.remaining === 0) {
        return <Note tone="warn">سهمیهٔ ساخت نقشهٔ راهِ پلنت تموم شده.</Note>
      }
      return (
        <>
          <Row label="هزینهٔ ساخت" value="از سهمیهٔ پلنت" strong last={check.remaining === null} />
          {check.remaining !== null && <Row label="باقی‌مونده" value={`${toFa(check.remaining)} بار`} last />}
        </>
      )
    case 'locked':
      return <Note tone="warn">ساخت نقشهٔ راه توی پلن فعلیت نیست.</Note>
    case 'unknown':
      return <Note>الان نتونستم هزینه رو بخونم؛ ساخت نقشهٔ راه از موجودی یا سهمیه‌ات کم می‌کنه.</Note>
  }
}

function Row({ label, value, strong, last }: { label: string; value: string; strong?: boolean; last?: boolean }) {
  return (
    <Box sx={{
      display: 'flex', alignItems: 'center', justifyContent: 'space-between', py: '10px',
      borderBottom: last ? 0 : `1px solid ${tokens.border}`,
    }}>
      <Typography sx={{ fontSize: 13, color: tokens.muted }}>{label}</Typography>
      <Typography sx={{ fontSize: strong ? 15 : 14, fontWeight: 800, color: tokens.fg }}>{value}</Typography>
    </Box>
  )
}

function Note({ children, tone }: { children: React.ReactNode; tone?: 'warn' }) {
  return (
    <Typography sx={{
      py: '10px', fontSize: 12.5, lineHeight: 1.9,
      color: tone === 'warn' ? tokens.warningText : tokens.muted,
    }}>
      {children}
    </Typography>
  )
}
