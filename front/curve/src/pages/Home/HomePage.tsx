import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { IconButton } from '../../shared/components/IconButton'
import { SectionTitle } from '../../shared/components/SectionTitle'
import { PrimaryButton } from '../../shared/components/Buttons'
import { AppIcon } from '../../shared/icons/AppIcon'
import { QuickTileGrid } from './components/QuickTileGrid'
import { PlanList } from './components/PlanList'
import { RoadmapTeaser } from './components/RoadmapTeaser'
import { useHomeData } from './useHomeData'
import { todayFa } from '../../utils/faDate'
import { toFa } from '../../utils/faDigits'
import { homeProgressSummary } from '../../shared/api/roadmapMappers'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'

export function HomePage() {
  const nav = useNavigate()
  const home = useHomeData()
  useDocumentTitle('خانه')

  const continueTo = home.active && home.continueNode
    ? `/app/roadmap/${home.active.roadmapId}/lesson/${home.continueNode.nodeId}`
    : null
  const quizTo = home.active && home.continueNode
    ? `/app/quiz?roadmap=${home.active.roadmapId}&node=${home.continueNode.nodeId}`
    : null

  return (
    <Box className="ta-stagger">
      <Box component="header" sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', minHeight: 48, mb: 1 }}>
        <Box>
          <Typography component="h1" sx={{ m: 0, fontSize: 22, fontWeight: 800, letterSpacing: '-0.03em' }}>
            سلام 👋
          </Typography>
          <Typography sx={{ m: '4px 0 0', color: tokens.navySoft, fontSize: 12, fontWeight: 500 }}>
            {todayFa()}
          </Typography>
        </Box>
        <IconButton icon="bell" aria-label="اعلان‌ها" onClick={() => nav('/notifications')} />
      </Box>

      {home.status === 'loading' && (
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '40px' }}>در حال بارگذاری…</Typography>
      )}

      {home.status === 'error' && (
        <Box sx={{ textAlign: 'center', mt: '40px' }}>
          <Typography sx={{ color: tokens.muted, fontSize: 13, mb: '12px' }}>{home.error}</Typography>
          <PrimaryButton onClick={home.reload}>تلاش دوباره</PrimaryButton>
        </Box>
      )}

      {home.status === 'empty' && (
        <Box className="ta-home-empty" sx={{ textAlign: 'center', mt: '32px', px: 2 }}>
          <Typography sx={{ fontSize: 15, fontWeight: 700, mb: '6px' }}>هنوز نقشهٔ راهی نساخته‌ای</Typography>
          <Typography sx={{ color: tokens.muted, fontSize: 12, mb: '16px' }}>
            با همدرس صحبت کن تا اولین نقشهٔ راه یادگیری‌ات را از روی کتاب بسازد.
          </Typography>
          <PrimaryButton startIcon={<AppIcon name="chat" sx={{ '& svg': { width: 18, height: 18 } }} />} onClick={() => nav('/app/tutor')}>
            ساخت اولین نقشه
          </PrimaryButton>
        </Box>
      )}

      {home.status === 'ready' && (
        <>
          <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: '7px', px: '12px', py: '8px', mb: '14px', borderRadius: '12px', backgroundColor: tokens.aquaSoft, color: '#0b5f59', fontSize: 12, fontWeight: 700 }}>
            <AppIcon name="map" sx={{ '& svg': { width: 15, height: 15 } }} />
            {homeProgressSummary(home.roadmapCount, home.totalSteps)}
          </Box>

          <QuickTileGrid continueTo={continueTo} quizTo={quizTo} />

          {home.active && home.plan.length > 0 && (
            <Box sx={{ mb: 1 }}>
              <SectionTitle title="برنامهٔ امروز" meta={`${toFa(home.plan.length)} مرحله`} />
              <PlanList items={home.plan} roadmapId={home.active.roadmapId} />
            </Box>
          )}

          <Box sx={{ mb: 1 }}>
            <SectionTitle title="نقشه‌های راه" actionLabel="همه" onAction={() => nav('/app/roadmap')} />
            <RoadmapTeaser items={home.teaser} />
          </Box>

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, color: tokens.muted, fontSize: 11 }}>
            <AppIcon name="robot" sx={{ '& svg': { width: 16, height: 16 } }} />
            <span>با همدرس هر زمان سؤال داشتی بپرس.</span>
          </Box>
        </>
      )}
    </Box>
  )
}
