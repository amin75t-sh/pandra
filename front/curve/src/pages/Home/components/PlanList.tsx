import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { homePlan } from '../../../shared/data/mockData'

/**
 * Today's plan — vertical list of sessions with a status pill. The active
 * item shows a green dot beside its status (in-progress). Mirrors `.plan-list`.
 */
export function PlanList() {
  return (
    <Card className="ta-plan-list" p="2px 14px" surface="#ffffff" sx={{ borderRadius: '18px' }}>
      {homePlan.map((item, i) => (
        <Box
          key={item.title}
          className="ta-plan-item"
          sx={{
            display: 'grid',
            gridTemplateColumns: '10px 1fr auto',
            gap: '10px',
            alignItems: 'center',
            minHeight: 58,
            borderBottom: i < homePlan.length - 1 ? `1px solid ${tokens.border}` : 'none',
          }}
        >
          <Box sx={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: '#0f766e' }} />
          <Box>
            <Typography component="strong" sx={{ display: 'block', fontSize: 13 }}>
              {item.title}
            </Typography>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 10 }}>
              {item.time}
            </Typography>
          </Box>
          <Box
            component="span"
            sx={{ display: 'flex', alignItems: 'center', gap: '4px', color: tokens.muted, fontSize: 10 }}
          >
            {item.active && (
              <Box component="i" sx={{ width: 7, height: 7, borderRadius: '50%', backgroundColor: '#16a34a' }} />
            )}
            {item.status}
          </Box>
        </Box>
      ))}
    </Card>
  )
}
