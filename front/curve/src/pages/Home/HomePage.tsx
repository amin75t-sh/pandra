import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, iconSize } from '../../theme/tokens'
import { PrimaryButton } from '../../shared/components/Buttons'
import { AppIcon } from '../../shared/icons/AppIcon'
import { HomeHeader } from './components/HomeHeader'
import { HeroCarousel } from './components/HeroCarousel'
import { QuickTileGrid } from './components/QuickTileGrid'
import { DailyChallengeCard } from './components/DailyChallengeCard'
import { FinalExamCard } from './components/FinalExamCard'
import { PlanList } from './components/PlanList'
import { RoadmapTeaser } from './components/RoadmapTeaser'
import { NotificationPermissionSheet } from './components/NotificationPermissionSheet'
import { FreeCreditNotice } from './components/FreeCreditNotice'
import { useHomeData } from './useHomeData'
import { HomeSkeleton } from '../../shared/components/Skeletons'
import { toFa } from '../../utils/faDigits'
import { homeProgressSummary } from '../../shared/api/roadmapMappers'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useAuth } from '../../shared/hooks/useAuth'
import { isPrimaryUser } from '../../shared/primary'
import heroBanner from '../../assets/mascot/hero-panda-banner.webp'

export function HomePage() {
  const nav = useNavigate()
  const { user } = useAuth()
  const primaryUser = isPrimaryUser(user)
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
      <HomeHeader />
      <FreeCreditNotice />
      <HeroCarousel slides={[{ src: heroBanner, alt: 'پاندرابات — دستیار هوش مصنوعی شما، همیشه آنلاین' }]} />
      {home.status === 'loading' && (
        <Box aria-busy="true"><HomeSkeleton /></Box>
      )}

      {home.status === 'error' && (
        <Box sx={{ textAlign: 'center', mt: '40px' }}>
          <Typography sx={{ color: tokens.muted, fontSize: 13, mb: '12px' }}>{home.error}</Typography>
          <PrimaryButton onClick={home.reload}>تلاش دوباره</PrimaryButton>
        </Box>
      )}

      {home.status === 'empty' && (
        <>
        <Box className="ta-home-empty" sx={{ textAlign: 'center', mt: '32px', px: 2 }}>
          <Typography sx={{ fontSize: 15, fontWeight: 700, mb: '6px' }}>هنوز درسنامه‌ای نساخته‌ای</Typography>
          <Typography sx={{ color: tokens.muted, fontSize: 12, mb: '16px' }}>
            با پاندرابات صحبت کن تا اولین درسنامهٔ یادگیری‌ات را از روی کتاب بسازد.
          </Typography>
          <PrimaryButton startIcon={<AppIcon name="chat" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />} onClick={() => nav('/app/tutor')}>
            ساخت اولین درسنامه
          </PrimaryButton>
        </Box>
        {!primaryUser && (
          <Box sx={{ mt: '24px' }}>
            <FinalExamCard />
          </Box>
        )}
        </>
      )}

      {home.status === 'ready' && (
        <>
          <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: '7px', minHeight: 36, px: '12px', mb: '14px', borderRadius: '12px', backgroundColor: tokens.aquaSoft, color: tokens.accent, fontSize: 11.5, fontWeight: 750 }}>
            <AppIcon name="map" sx={{ '& svg': { width: 15, height: 15 } }} />
            {homeProgressSummary(home.roadmapCount, home.totalSteps)}
          </Box>

          <QuickTileGrid continueTo={continueTo} quizTo={quizTo} />

          {!primaryUser && <DailyChallengeCard />}

          {!primaryUser && <FinalExamCard />}

          {home.active && home.plan.length > 0 && (
            <Box sx={{ mb: '16px' }}>
              <PlanList
                items={home.plan}
                roadmapId={home.active.roadmapId}
                title="برنامهٔ امروز"
                meta={`${toFa(home.plan.length)} مرحله`}
              />
            </Box>
          )}

          <Box sx={{ mb: '12px' }}>
            <RoadmapTeaser
              items={home.teaser}
              title="درسنامه"
              meta={`${toFa(home.totalSteps)} مرحله`}
            />
          </Box>

         
        </>
      )}

      <NotificationPermissionSheet ready={home.status !== 'loading'} />
    </Box>
  )
}
