import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { DIFFICULTY_LABEL } from '../../../shared/api/roadmapMappers'
import { MarkdownText } from '../../../shared/components/MarkdownText'

interface PlanRow { nodeId: string; header: string; difficulty: 'easy' | 'medium' | 'hard' }

export function PlanList({ items, roadmapId }: { items: PlanRow[]; roadmapId: string }) {
  const nav = useNavigate()
  return (
    <Card className="ta-plan-list" p="2px 14px" surface="#ffffff" sx={{ borderRadius: '18px' }}>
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
              display: 'grid', gridTemplateColumns: '10px 1fr auto', gap: '10px',
              alignItems: 'center', minHeight: 58, cursor: 'pointer', outline: 'none',
              borderBottom: i < items.length - 1 ? `1px solid ${tokens.border}` : 'none',
              '&:focus-visible': { boxShadow: `inset 0 0 0 2px ${tokens.teal}`, borderRadius: '10px' },
            }}
          >
            <Box sx={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: '#0f766e' }} />
            <MarkdownText component="strong" variant="inline" sx={{ fontSize: 13, fontWeight: 700 }}>{item.header}</MarkdownText>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 10 }}>
              {DIFFICULTY_LABEL[item.difficulty]}
            </Typography>
          </Box>
        )
      })}
    </Card>
  )
}
