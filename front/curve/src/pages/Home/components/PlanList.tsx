import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { DIFFICULTY_LABEL } from '../../../shared/api/roadmapMappers'
import { MarkdownText } from '../../../shared/components/MarkdownText'

interface PlanRow { nodeId: string; header: string; difficulty: 'easy' | 'medium' | 'hard' }

export function PlanList({ items, roadmapId }: { items: PlanRow[]; roadmapId: string }) {
  const nav = useNavigate()
  return (
    <Card className="ta-plan-list" p="0 14px" surface={tokens.surface} sx={{ borderRadius: '18px', overflow: 'hidden' }}>
      {items.map((item, i) => {
        const open = () => nav(`/app/roadmap/${roadmapId}/lesson/${item.nodeId}`)
        return (
          <Box
            key={item.nodeId}
            role="button"
            tabIndex={0}
            onClick={open}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() } }}
            className="ta-plan-item"
            sx={{
              display: 'grid',
              gridTemplateColumns: '28px minmax(0, 1fr) 44px',
              gap: '8px',
              alignItems: 'center',
              minHeight: 58,
              py: '8px',
              cursor: 'pointer',
              outline: 'none',
              borderBottom: i < items.length - 1 ? `1px solid ${tokens.border}` : 'none',
              '&:focus-visible': { boxShadow: `inset 0 0 0 2px ${tokens.teal}`, borderRadius: '10px' },
            }}
          >
            <Box
              sx={{
                width: 26, height: 26, borderRadius: '50%', display: 'grid', placeItems: 'center',
                backgroundColor: tokens.aquaSoft, color: tokens.tealDark,
              }}
            >
              <AppIcon name="chevron" sx={{ '& svg': { width: 13, height: 13 } }} />
            </Box>
            <MarkdownText
              component="strong"
              variant="inline"
              sx={{ minWidth: 0, fontSize: 12.5, lineHeight: 1.75, fontWeight: 750, overflowWrap: 'anywhere', '& p': { m: 0 } }}
            >
              {item.header}
            </MarkdownText>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 10, textAlign: 'end', whiteSpace: 'nowrap' }}>
              {DIFFICULTY_LABEL[item.difficulty]}
            </Typography>
          </Box>
        )
      })}
    </Card>
  )
}
