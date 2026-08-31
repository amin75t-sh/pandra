import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, radii } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { ProgressTrack } from '../../../shared/components/ProgressTrack'
import type { Roadmap as RoadmapCardData } from '../../../shared/types/roadmap'
import { MarkdownText } from '../../../shared/components/MarkdownText'

/**
 * Home roadmap teaser — a card-local header (title + step count) above the
 * active roadmap's title and real progress bar. Tapping anywhere opens the
 * detail screen.
 */
export function RoadmapTeaser({
  items,
  title,
  meta,
}: {
  items: RoadmapCardData[]
  title: string
  meta: ReactNode
}) {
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
      <Card
        sx={{
          display: 'flex',
          flexDirection: 'column',
          gap: '12px',
          p: '12px',
          border: `1px solid ${tokens.border}`,
          borderRadius: `${radii.md}px`,
          '&:active': { backgroundColor: tokens.aquaPale },
        }}
      >
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Typography component="h2" sx={{ m: 0, fontSize: 15, lineHeight: '23px', fontWeight: 700, letterSpacing: '-0.3px', color: tokens.fg }}>
            {title}
          </Typography>
          <Typography component="span" sx={{ color: tokens.accentMuted, fontSize: 11, lineHeight: '17px', whiteSpace: 'nowrap' }}>
            {meta}
          </Typography>
        </Box>

        <Box sx={{ height: '5px', flexShrink: 0, backgroundColor: tokens.border }} />

        <Box>
          <MarkdownText
            component="h3"
            variant="inline"
            color={tokens.accent}
            sx={{ m: 0, fontSize: 15, lineHeight: '23px',marginBottom:"10px", fontWeight: 700, '& p': { m: 0 } }}
          >
            {first.title}
          </MarkdownText>
          <ProgressTrack value={first.progress} my="12px 0 0" />
        </Box>
      </Card>
    </Box>
  )
}
