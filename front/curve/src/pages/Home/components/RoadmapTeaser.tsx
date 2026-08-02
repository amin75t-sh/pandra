import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { ProgressTrack } from '../../../shared/components/ProgressTrack'
import { Chip } from '../../../shared/components/Chip'
import { pct } from '../../../utils/format'
import type { Roadmap as RoadmapCardData } from '../../../shared/types/roadmap'
import { MarkdownText } from '../../../shared/components/MarkdownText'

/**
 * Home roadmaps teaser — shows the first active roadmap as a tappable card.
 * Clicking opens the detail screen. Mirrors a single `.lib-card`.
 */
export function RoadmapTeaser({ items }: { items: RoadmapCardData[] }) {
  const nav = useNavigate()
  const first = items[0]
  if (!first) return null
  return (
    <Box
      component="button"
      type="button"
      onClick={() => nav(`/app/roadmap/${first.id}`)}
      className="ta-lib-card"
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
            backgroundColor: tokens.aquaSoft,
            color: '#0b5f59',
          }}
        >
          <AppIcon name="book" sx={{ '& svg': { width: 18, height: 18 } }} />
        </Box>
        <Box sx={{ minWidth: 0 }}>
          <MarkdownText component="h3" variant="inline" sx={{ m: 0, fontSize: 14, fontWeight: 700 }}>
            {first.title}
          </MarkdownText>
          <Typography component="small" sx={{ display: 'block', color: tokens.muted, fontSize: 10, mt: '1px' }}>
            {first.source}
          </Typography>
        </Box>
        <Typography sx={{ fontSize: 13, fontWeight: 800, color: '#0b5f59', fontVariantNumeric: 'tabular-nums' }}>
          {pct(first.progress)}
        </Typography>
      </Box>
      <ProgressTrack value={first.progress} my="10px" />
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
        <Chip icon="chat" variant="origin">از گفتگو</Chip>
        {first.today && (
          <Chip icon="bolt" variant="live">مرحلهٔ امروز آماده است</Chip>
        )}
      </Box>
    </Box>
  )
}
