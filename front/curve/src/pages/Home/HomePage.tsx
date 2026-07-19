import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { IconButton } from '../../shared/components/IconButton'
import { SectionTitle } from '../../shared/components/SectionTitle'
import { AppIcon } from '../../shared/icons/AppIcon'
import { DayGoalRing } from './components/DayGoalRing'
import { QuickTileGrid } from './components/QuickTileGrid'
import { PlanList } from './components/PlanList'
import { RoadmapTeaser } from './components/RoadmapTeaser'
import { homeGreeting, homePlan } from '../../shared/data/mockData'

/** Home — today's focus: daily goal, quick actions, plan, roadmap teaser. */
export function HomePage() {
  const nav = useNavigate()
  return (
    <Box className="ta-stagger">
      {/* Greeting + bell */}
      <Box
        component="header"
        sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', minHeight: 48, mb: 1 }}
      >
        <Box>
          <Typography component="h1" sx={{ m: 0, fontSize: 22, fontWeight: 800, letterSpacing: '-0.03em' }}>
            سلام {homeGreeting.name}
          </Typography>
          <Typography sx={{ m: '4px 0 0', color: tokens.navySoft, fontSize: 12, fontWeight: 500 }}>
            {homeGreeting.date}
          </Typography>
        </Box>
        <IconButton icon="bell" aria-label="اعلان‌ها" onClick={() => nav('/notifications')} />
      </Box>

      <DayGoalRing />
      <QuickTileGrid />

      <Box sx={{ mb: 1 }}>
        <SectionTitle title="برنامهٔ امروز" meta="۳ جلسه · ۶۰ دقیقه" />
        <PlanList />
      </Box>

      <Box sx={{ mb: 1 }}>
        <SectionTitle
          title="نقشه‌های راه"
          actionLabel="همه"
          onAction={() => nav('/app/roadmap')}
        />
        <RoadmapTeaser />
      </Box>

      {/* keep the ask-AI hint legible against the teal nav */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, color: tokens.muted, fontSize: 11 }}>
        <AppIcon name="robot" sx={{ '& svg': { width: 16, height: 16 } }} />
        <span>با AI Teacher هر زمان سؤال داشتی بپرس.</span>
      </Box>
      {/* plan count reference for clarity */}
      <Box sx={{ display: 'none' }}>{homePlan.length}</Box>
    </Box>
  )
}
