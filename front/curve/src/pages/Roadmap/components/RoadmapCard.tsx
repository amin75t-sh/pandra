import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { ProgressTrack } from '../../../shared/components/ProgressTrack'
import { Chip } from '../../../shared/components/Chip'
import { pct } from '../../../utils/format'
import type { Roadmap } from '../../../shared/types/roadmap'
import { MarkdownText } from '../../../shared/components/MarkdownText'

export interface RoadmapCardProps {
  roadmap: Roadmap
}

/** Library card — badge, title, progress %, bar, and origin/status chips. */
export function RoadmapCard({ roadmap }: RoadmapCardProps) {
  const nav = useNavigate()
  const done = roadmap.state === 'done'
  const fill = done ? tokens.success1 : tokens.teal

  return (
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
        backgroundColor: '#ffffff',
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
            backgroundColor: done ? 'rgba(22,163,74,0.14)' : tokens.aquaSoft,
            color: done ? tokens.success1 : tokens.tealDark,
          }}
        >
          <AppIcon name={done ? 'medal' : 'book'} sx={{ '& svg': { width: 18, height: 18 } }} />
        </Box>
        <Box sx={{ minWidth: 0 }}>
          <MarkdownText component="h3" variant="inline" sx={{ m: 0, fontSize: 14, fontWeight: 700 }}>
            {roadmap.title}
          </MarkdownText>
          <Typography component="small" sx={{ display: 'block', color: tokens.muted, fontSize: 10, mt: '1px' }}>
            {roadmap.source}
          </Typography>
        </Box>
        <Typography
          sx={{ fontSize: 13, fontWeight: 800, color: done ? tokens.success1 : tokens.tealDark, fontVariantNumeric: 'tabular-nums' }}
        >
          {pct(roadmap.progress)}
        </Typography>
      </Box>

      <ProgressTrack value={roadmap.progress} color={fill} my="10px" />

      <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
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
  )
}
