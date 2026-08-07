import { Box } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { ProgressTrack } from '../../../shared/components/ProgressTrack'
import type { Roadmap as RoadmapCardData } from '../../../shared/types/roadmap'
import { MarkdownText } from '../../../shared/components/MarkdownText'

/**
 * Home roadmap teaser — the active roadmap's title and real progress bar.
 * Tapping opens the detail screen. Simplified to match the redesign (no
 * icon tile / origin chips — just title + progress, like a single road step).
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
      sx={{ display: 'block', width: '100%', p: 0, border: 0, background: 'none', cursor: 'pointer', textAlign: 'start' }}
    >
      <Card p="14px" sx={{ borderRadius: '18px', '&:active': { backgroundColor: tokens.aquaPale } }}>
        <MarkdownText component="h3" variant="inline" sx={{ m: 0, fontSize: 14, fontWeight: 700 }}>
          {first.title}
        </MarkdownText>
        <ProgressTrack value={first.progress} my="10px" />
      </Card>
    </Box>
  )
}
