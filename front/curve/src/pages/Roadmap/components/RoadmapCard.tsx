import { useState } from 'react'
import { Box, Dialog, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, iconSize } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { ProgressTrack } from '../../../shared/components/ProgressTrack'
import { Chip } from '../../../shared/components/Chip'
import { IconButton } from '../../../shared/components/IconButton'
import { DangerButton, SecondaryButton } from '../../../shared/components/Buttons'
import { pct } from '../../../utils/format'
import type { Roadmap } from '../../../shared/types/roadmap'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { deleteRoadmap } from '../../../shared/api/roadmapApi'
import { errorMessage } from '../../../shared/api/client'

export interface RoadmapCardProps {
  roadmap: Roadmap
  /** Called after a successful delete so the library can drop the row. */
  onDeleted?: (roadmapId: string) => void
}

/** Library card — badge, title, progress %, bar, and origin/status chips.
 *
 * The card itself is a <button>, so the delete control is a SIBLING overlaid on
 * it rather than a child: nesting a button inside a button is invalid HTML and
 * browsers drop the inner one. */
export function RoadmapCard({ roadmap, onDeleted }: RoadmapCardProps) {
  const nav = useNavigate()
  const done = roadmap.state === 'done'
  const fill = done ? tokens.success1 : tokens.teal
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const remove = async () => {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await deleteRoadmap(roadmap.id)
      setConfirming(false)
      onDeleted?.(roadmap.id)
    } catch (e: unknown) {
      setError(errorMessage(e, 'حذف درسنامه ناموفق بود.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Box sx={{ position: 'relative' }}>
    <Box
      component="button"
      type="button"
      onClick={() => nav(`/app/roadmap/${roadmap.id}`)}
      className="ta-lib-card"
      data-state={roadmap.state}
      sx={{
        width: '100%',
        p: '13px',
        borderRadius: '18px',
        border: `1px solid ${tokens.border}`,
        backgroundColor: tokens.surface,
        cursor: 'pointer',
        textAlign: 'start',
        boxShadow: 'none',
        color: 'inherit',
        '&:active': { backgroundColor: tokens.aquaPale },
      }}
    >
      <Box sx={{ display: 'grid', gridTemplateColumns: '38px 1fr auto', gap: '10px', alignItems: 'start' }}>
        <Box
          sx={{
            width: 38,
            height: 38,
            display: 'grid',
            placeItems: 'center',
            borderRadius: '11px',
            backgroundColor: done ? tokens.successSoft : tokens.aquaSoft,
            color: done ? tokens.success1 : tokens.accent,
          }}
        >
          <AppIcon name={done ? 'medal' : 'book'} sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
        </Box>
        <Box sx={{ minWidth: 0 }}>
          <MarkdownText component="h3" variant="inline" sx={{ m: 0, fontSize: 14, fontWeight: 700 }}>
            {roadmap.title}
          </MarkdownText>
          <Typography component="small" sx={{ display: 'block', color: tokens.muted, fontSize: 11, mt: '1px' }}>
            {roadmap.source}
          </Typography>
        </Box>
        <Typography
          sx={{ fontSize: 13, fontWeight: 800, color: done ? tokens.success1 : tokens.accent, fontVariantNumeric: 'tabular-nums' }}
        >
          {pct(roadmap.progress)}
        </Typography>
      </Box>

      <ProgressTrack value={roadmap.progress} color={fill} my="10px" />

      {/* padding-inline-end keeps chips clear of the overlaid delete button */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap', paddingInlineEnd: '44px' }}>
        {roadmap.fromChat && (
          <Chip icon="chat" variant="origin">از گفتگو</Chip>
        )}
        {roadmap.today && (
          <Chip icon="bolt" variant="live">مرحلهٔ امروز آماده است</Chip>
        )}
        {roadmap.fresh && (
          <Chip icon="calendar">تازه ساخته شد</Chip>
        )}
        {done && <Chip icon="medal" variant="reward">نشان طلایی</Chip>}
      </Box>
    </Box>

      <IconButton
        icon="trash"
        variant="plain"
        aria-label={`حذف درسنامهٔ ${roadmap.title}`}
        onClick={() => setConfirming(true)}
        sx={{
          position: 'absolute',
          bottom: 4,
          insetInlineEnd: 4,
          width: 40,
          height: 40,
          color: tokens.muted,
          '&:hover': { color: tokens.error1 },
        }}
      />

      <Dialog
        open={confirming}
        onClose={() => (busy ? undefined : setConfirming(false))}
        slotProps={{ paper: { sx: { borderRadius: '22px', p: '24px 20px', maxWidth: 320, textAlign: 'center', bgcolor: tokens.bg } } }}
      >
        <Typography component="h2" sx={{ m: 0, fontSize: 17, fontWeight: 800 }}>
          این درسنامه حذف شود؟
        </Typography>
        <Typography sx={{ mt: '8px', mb: '18px', fontSize: 13, color: tokens.muted, lineHeight: 1.9 }}>
          «{roadmap.title}» با همهٔ درس‌ها و آزمون‌هایش پاک می‌شود و برگشت‌پذیر نیست.
        </Typography>
        {error && (
          <Typography role="alert" sx={{ mb: '12px', fontSize: 12, color: tokens.error1 }}>
            {error}
          </Typography>
        )}
        <Box sx={{ display: 'grid', gap: '8px' }}>
          <DangerButton disabled={busy} onClick={() => void remove()}>
            {busy ? 'در حال حذف…' : 'حذف درسنامه'}
          </DangerButton>
          <SecondaryButton disabled={busy} onClick={() => setConfirming(false)}>
            انصراف
          </SecondaryButton>
        </Box>
      </Dialog>
    </Box>
  )
}
