import { useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import {
  acceptRoadmapSuggestion,
  declineRoadmapSuggestion,
  type RoadmapSuggestionStatus,
} from '../../../shared/api/tutorApi'
import { useToast } from '../../../shared/components/Toast'
import { errorMessage } from '../../../shared/api/client'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { tokens } from '../../../theme/tokens'
import { invalidateBambooBalance } from '../../../shared/hooks/useBambooBalance'
import { RoadmapCostSheet } from './RoadmapCostSheet'

interface Props {
  sessionId: string
  messageId: string
  title: string
  subject: string
  status: RoadmapSuggestionStatus
  roadmapId?: string | null
  /** Open the price sheet now, unprompted: the learner asked for this
   *  roadmap themselves, so «do you want one?» would be asking twice. */
  openCostSheet?: boolean
  onCostSheetOpened?: () => void
  /** Called after a state change so the parent can patch its messages array. */
  onUpdate: (patch: { status: RoadmapSuggestionStatus; roadmap_id?: string | null }) => void
}

/** Inline card under an AI answer: lets the user accept or decline turning the
 * topic into a full roadmap. Status-aware: pending/accepted/created/declined/failed.
 * Accepting (and retrying) first opens `RoadmapCostSheet`, which shows the
 * price; the build is only requested once the learner confirms there. */
export function RoadmapSuggestionCard({
  sessionId, messageId, title, subject: _subject, status, roadmapId, onUpdate,
  openCostSheet, onCostSheetOpened,
}: Props) {
  const nav = useNavigate()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const [sheetOpen, setSheetOpen] = useState(false)

  useEffect(() => {
    if (!openCostSheet) return
    if (status === 'pending') setSheetOpen(true)
    onCostSheetOpened?.()
  }, [openCostSheet, status, onCostSheetOpened])

  if (status === 'declined') return null

  async function onConfirm() {
    setBusy(true)
    try {
      await acceptRoadmapSuggestion(sessionId, messageId)
      invalidateBambooBalance()
      setSheetOpen(false)
      setBusy(false)
      onUpdate({ status: 'accepted' })
    } catch (e: unknown) {
      // A 402 opens the paywall sheet on its own; close ours so it isn't stacked under it.
      setSheetOpen(false)
      toast.show(errorMessage(e, 'پذیرش پیشنهاد ناموفق بود.'))
      setBusy(false)
    }
  }

  const sheet = (
    <RoadmapCostSheet
      open={sheetOpen}
      title={title}
      busy={busy}
      onClose={() => setSheetOpen(false)}
      onConfirm={onConfirm}
    />
  )

  async function onDecline() {
    setBusy(true)
    try {
      await declineRoadmapSuggestion(sessionId, messageId)
      onUpdate({ status: 'declined' })
    } catch (e: unknown) {
      toast.show(errorMessage(e, 'رد پیشنهاد ناموفق بود.'))
      setBusy(false)
    }
  }

  // ---- created ------------------------------------------------------------
  if (status === 'created' && roadmapId) {
    return (
      <CardShell tone="ok">
        <Box sx={textStyle}>
          نقشهٔ راهِ «<MarkdownText variant="inline" color="inherit" sx={{ fontSize: 'inherit' }}>{title}</MarkdownText>» آماده شد!
        </Box>
        <Box sx={{ display: 'flex', gap: '8px' }}>
          <TealButton onClick={() => nav(`/app/roadmap/${roadmapId}`)}>مشاهده</TealButton>
        </Box>
      </CardShell>
    )
  }

  // ---- accepted (building) ------------------------------------------------
  if (status === 'accepted') {
    return (
      <CardShell tone="building">
        <Typography sx={textStyle}>در حال ساخت نقشهٔ راه…</Typography>
      </CardShell>
    )
  }

  // ---- failed (retryable) -------------------------------------------------
  if (status === 'failed') {
    return (
      <CardShell tone="warn">
        <Typography sx={textStyle}>ساخت نقشهٔ راه ناموفق بود.</Typography>
        <Box sx={{ display: 'flex', gap: '8px' }}>
          <TealButton onClick={() => setSheetOpen(true)} disabled={busy}>تلاش دوباره</TealButton>
        </Box>
        {sheet}
      </CardShell>
    )
  }

  // ---- pending (default) --------------------------------------------------
  return (
    <CardShell tone="ask">
      <Box sx={{ ...textStyle, mb: '9px' }}>
        می‌خوای یک نقشهٔ راه کامل برای «<MarkdownText variant="inline" color="inherit" sx={{ fontSize: 'inherit' }}>{title}</MarkdownText>» بسازه؟
      </Box>
      <Box sx={{ display: 'flex', gap: '8px' }}>
        <TealButton onClick={() => setSheetOpen(true)} disabled={busy}>
          {busy ? 'یک لحظه…' : 'بله، بساز'}
        </TealButton>
        <OutlineButton onClick={onDecline} disabled={busy}>خیر</OutlineButton>
      </Box>
      {sheet}
    </CardShell>
  )
}

// ---- small presentational helpers (keep file focused) ---------------------
const textStyle = { m: 0, fontSize: 12.5 } as const

const toneStyles = {
  ask:      { border: `1px dashed ${tokens.primaryLow}`, backgroundColor: tokens.primaryLow },
  building: { border: `1px solid ${tokens.primaryLow}`,  backgroundColor: tokens.primaryLow },
  ok:       { border: `1px solid ${tokens.successSoft}`,   backgroundColor: tokens.successSoft },
  warn:     { border: '1px solid rgba(180,83,9,0.45)',    backgroundColor: 'rgba(180,83,9,0.06)' },
} as const

function CardShell({ tone, children }: { tone: keyof typeof toneStyles; children: React.ReactNode }) {
  return (
    <Box sx={{
      alignSelf: 'flex-end', maxWidth: '86%', mt: '-4px',
      p: '11px 13px', borderRadius: '15px', ...toneStyles[tone],
    }}>
      {children}
    </Box>
  )
}

function TealButton({ children, onClick, disabled }: {
  children: React.ReactNode; onClick: () => void; disabled?: boolean
}) {
  return (
    <Box component="button" type="button" onClick={onClick} disabled={disabled} sx={{
      flex: 1, height: 36, border: 0, borderRadius: '11px', color: tokens.accentOn,
      backgroundColor: tokens.teal, fontWeight: 700, fontSize: 12,
      cursor: disabled ? 'wait' : 'pointer', opacity: disabled ? 0.7 : 1,
    }}>{children}</Box>
  )
}

function OutlineButton({ children, onClick, disabled }: {
  children: React.ReactNode; onClick: () => void; disabled?: boolean
}) {
  return (
    <Box component="button" type="button" onClick={onClick} disabled={disabled} sx={{
      flex: 1, height: 36, borderRadius: '11px',
      border: `1px solid ${tokens.primaryLow}`, backgroundColor: tokens.surface,
      color: tokens.teal, fontWeight: 700, fontSize: 12,
      cursor: disabled ? 'wait' : 'pointer',
    }}>{children}</Box>
  )
}
