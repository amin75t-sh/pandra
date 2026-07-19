import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { ProgressRing } from '../../shared/components/ProgressRing'
import { RobotAvatar } from '../../shared/components/RobotAvatar'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { SectionTitle } from '../../shared/components/SectionTitle'
import { AppIcon } from '../../shared/icons/AppIcon'
import { roadmapDetail } from '../../shared/data/mockData'
import { RoadStep } from './components/RoadStep'

/** Roadmap detail — goal hero, AI insight, the journey timeline, actions. */
export function RoadmapDetailPage() {
  const nav = useNavigate()
  const { id } = useParams()
  void id // design-only; the mock detail is the active roadmap

  return (
    <Box className="ta-stagger">
      <BackHeader title={roadmapDetail.title} subtitle={roadmapDetail.subtitle} onBack={() => nav(-1)} />

      {/* Goal hero */}
      <Card className="ta-goal-hero" p="18px" sx={{ display: 'grid', gridTemplateColumns: '92px 1fr', gap: '16px', alignItems: 'center', mb: '14px' }}>
        <ProgressRing value={roadmapDetail.progress} size={92} stroke={9}>
          <Box>
            <Typography component="strong" sx={{ fontSize: 20, fontWeight: 800 }}>
              {roadmapDetail.progress}٪
            </Typography>
            <Typography component="span" sx={{ display: 'block', fontSize: 9, color: tokens.muted }}>
              پیشرفت
            </Typography>
          </Box>
        </ProgressRing>
        <Box>
          <Box className="ta-goal-kicker" sx={{ display: 'inline-flex', alignItems: 'center', gap: '5px', color: '#0b5f59', fontSize: 11, fontWeight: 700 }}>
            <AppIcon name="chat" sx={{ '& svg': { width: 14, height: 14 } }} />
            {roadmapDetail.kicker}
          </Box>
          <Typography component="h2" sx={{ m: '5px 0 10px', fontSize: 17, letterSpacing: '-0.02em' }}>
            {roadmapDetail.goalTitle}
          </Typography>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '7px' }}>
            {roadmapDetail.metrics.map((m) => (
              <Box
                key={m.label}
                sx={{ textAlign: 'center', p: '7px 4px', borderRadius: '13px', backgroundColor: tokens.aquaPale }}
              >
                <Typography component="strong" sx={{ display: 'block', fontSize: 13, fontWeight: 800, whiteSpace: 'nowrap' }}>
                  {m.value}
                </Typography>
                <Typography component="small" sx={{ color: tokens.muted, fontSize: 9 }}>
                  {m.label}
                </Typography>
              </Box>
            ))}
          </Box>
        </Box>
      </Card>

      {/* AI insight */}
      <Card className="ta-insight-card" p="14px" sx={{ display: 'grid', gridTemplateColumns: '46px 1fr', gap: '11px', alignItems: 'center', mb: '20px' }}>
        <RobotAvatar size={46} radius={15} />
        <Box>
          <Typography component="h2" sx={{ m: 0, fontSize: 13 }}>
            مسیرت با عملکردت به‌روز می‌شود
          </Typography>
          <Typography sx={{ m: '2px 0 0', color: tokens.muted, fontSize: 11 }}>
            AI هر روز برنامه را با نتیجهٔ تمرین‌ها تنظیم می‌کند.
          </Typography>
        </Box>
      </Card>

      <Box className="ta-roadmap-title">
        <SectionTitle title="مراحل" meta={`${roadmapDetail.steps.length} مرحله`} />
      </Box>

      {/* Journey timeline */}
      <Box
        className="ta-roadmap"
        sx={{
          position: 'relative',
          paddingInlineStart: '34px',
          '&::before': {
            content: '""',
            position: 'absolute',
            top: '24px',
            bottom: '30px',
            insetInlineStart: '13px',
            width: '2px',
            background:
              'linear-gradient(#16a34a 0 22%, rgba(15,118,110,0.30))',
            borderRadius: '2px',
          },
        }}
      >
        {roadmapDetail.steps.map((step, i) => (
          <RoadStep key={step.n} step={step} index={i} />
        ))}
      </Box>

      <Box className="ta-road-actions" sx={{ display: 'grid', gap: '10px', mt: '16px' }}>
        <PrimaryButton startIcon={<AppIcon name="focus" sx={{ '& svg': { width: 19, height: 19 } }} />} onClick={() => nav('/app/quiz')}>
          ادامهٔ مرحلهٔ فعلی
        </PrimaryButton>
        <SecondaryButton startIcon={<AppIcon name="chat" sx={{ '& svg': { width: 19, height: 19 } }} />} onClick={() => nav('/app/tutor')}>
          تغییر مسیر با AI
        </SecondaryButton>
      </Box>
    </Box>
  )
}
