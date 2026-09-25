import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, iconSize } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { Chip } from '../../../shared/components/Chip'
import type { SessionCardData } from '../../../shared/api/adaptiveLearningMappers'

export interface AdaptiveSessionCardProps {
  session: SessionCardData
}

/** Library card for an AdaptiveLearning session — same visual language as
 * `RoadmapCard`, but for a session that may not have a roadmap yet (still
 * generating) or lives outside the Roadmap module's own tables, so it has no
 * delete action and its own routing per status (see `sessionsToLibraryCards`). */
export function AdaptiveSessionCard({ session }: AdaptiveSessionCardProps) {
  const nav = useNavigate()
  const done = session.cardStatus === 'done'
  const failed = session.cardStatus === 'failed'
  const generating = session.cardStatus === 'generating'

  return (
    <Box
      component="button"
      type="button"
      onClick={() => nav(session.href)}
      className="ta-lib-card"
      data-state={session.cardStatus}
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
          {generating ? (
            <CircularProgress size={18} sx={{ color: tokens.accent }} />
          ) : (
            <AppIcon name={done ? 'medal' : 'book'} sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
          )}
        </Box>
        <Box sx={{ minWidth: 0 }}>
          <Typography component="h3" sx={{ m: 0, fontSize: 14, fontWeight: 700 }}>
            {session.title}
          </Typography>
        </Box>
      </Box>

      <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap', mt: '10px' }}>
        <Chip variant={failed ? 'live' : generating ? 'default' : 'origin'}>{session.statusLabel}</Chip>
      </Box>
    </Box>
  )
}
