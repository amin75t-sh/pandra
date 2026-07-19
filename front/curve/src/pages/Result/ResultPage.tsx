import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { RobotAvatar } from '../../shared/components/RobotAvatar'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { AppIcon } from '../../shared/icons/AppIcon'
import { toFa } from '../../utils/faDigits'
import { quizResult } from '../../shared/data/mockData'

/** Quiz result — score ring, strengths/weaknesses analysis, AI next step. */
export function ResultPage() {
  const nav = useNavigate()
  const r = quizResult

  return (
    <Box className="ta-stagger">
      <BackHeader title="نتیجه آزمون" subtitle="تحلیل هوشمند عملکرد" onBack={() => nav('/app/home')} />

      {/* Score */}
      <Box className="ta-result-score" sx={{ textAlign: 'center' }}>
        <Typography component="h1" sx={{ m: '7px 0 17px', fontSize: 22, fontWeight: 800 }}>
          نتیجه آزمون <Box component="span" aria-hidden="true">🎉</Box>
        </Typography>
        <Box
          className="ta-score-ring"
          sx={{
            width: 190,
            height: 190,
            m: '0 auto 14px',
            borderRadius: '50%',
            display: 'grid',
            placeItems: 'center',
            position: 'relative',
            background: `conic-gradient(#0f766e 0 ${r.score}%, ${tokens.aquaSoft} ${r.score}% 100%)`,
          }}
        >
          <Box aria-hidden="true" sx={{ position: 'absolute', inset: '13px', borderRadius: '50%', backgroundColor: tokens.bg }} />
          <Box sx={{ position: 'relative', zIndex: 1, textAlign: 'center' }}>
            <Typography component="strong" dir="ltr" sx={{ display: 'block', fontSize: 38, lineHeight: 1, color: '#0b5f59' }}>
              {toFa(r.score)}٪
            </Typography>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 11 }}>
              دقت شما
            </Typography>
          </Box>
        </Box>
        <Typography className="ta-score-summary" sx={{ textAlign: 'center', mb: '18px', color: tokens.navySoft, fontWeight: 700 }}>
          {toFa(r.correct)} پاسخ درست از {toFa(r.total)} سؤال
        </Typography>
      </Box>

      {/* Analysis */}
      <Card className="ta-analysis-card" p="16px" sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
        <Box className="ta-analysis-col ta-analysis-col--good">
          <Typography component="h2" sx={{ m: '0 0 8px', fontSize: 13 }}>نقاط قوت</Typography>
          <Box sx={{ display: 'grid', gap: '7px' }}>
            {r.strengths.map((s) => (
              <Box key={s} sx={{ display: 'flex', alignItems: 'center', gap: '6px', color: tokens.muted, fontSize: 11 }}>
                <AppIcon name="correct" sx={{ color: '#16a34a', '& svg': { width: 15, height: 15, flex: '0 0 auto' } }} />
                {s}
              </Box>
            ))}
          </Box>
        </Box>
        <Box className="ta-analysis-col ta-analysis-col--weak" sx={{ borderInlineStart: `1px solid ${tokens.border}`, paddingInlineStart: '12px' }}>
          <Typography component="h2" sx={{ m: '0 0 8px', fontSize: 13 }}>نقاط ضعف</Typography>
          <Box sx={{ display: 'grid', gap: '7px' }}>
            {r.weaknesses.map((s) => (
              <Box key={s} sx={{ display: 'flex', alignItems: 'center', gap: '6px', color: tokens.muted, fontSize: 11 }}>
                <AppIcon name="target" sx={{ color: '#d97706', '& svg': { width: 15, height: 15, flex: '0 0 auto' } }} />
                {s}
              </Box>
            ))}
          </Box>
        </Box>
      </Card>

      {/* AI recommendation */}
      <Card className="ta-recommend-card" p="14px" sx={{ mt: '12px', mb: 0, display: 'grid', gridTemplateColumns: '46px 1fr', gap: '10px', alignItems: 'center' }}>
        <RobotAvatar size={46} radius={15} />
        <Box>
          <Typography component="h2" sx={{ m: 0, color: '#0b5f59', fontSize: 12 }}>پیشنهاد AI</Typography>
          <Typography sx={{ m: '2px 0 0', fontSize: 11 }}>{r.recommend}</Typography>
        </Box>
      </Card>

      {/* Actions */}
      <Box className="ta-button-stack" sx={{ display: 'grid', gap: '9px', mt: '16px' }}>
        <PrimaryButton onClick={() => nav('/app/quiz')}>بررسی سوالات</PrimaryButton>
        <SecondaryButton onClick={() => nav('/app/home')}>بازگشت به خانه</SecondaryButton>
      </Box>
    </Box>
  )
}
