import { Box, Typography } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { RobotAvatar } from '../../shared/components/RobotAvatar'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { toFa } from '../../utils/faDigits'

interface QuizResultState {
  score: number
  correct: number
  total: number
}

/** Quiz result — real score ring from the finished quiz (passed via router
 * state). No fabricated strengths/weaknesses: the quiz backend returns no such
 * analysis, so we show an honest score + an encouragement keyed to the score. */
export function ResultPage() {
  const nav = useNavigate()
  const state = useLocation().state as QuizResultState | null

  // Direct navigation (no finished quiz) → nothing to show.
  if (!state) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="نتیجه آزمون" onBack={() => nav('/app/home')} />
        <Box sx={{ textAlign: 'center', mt: '48px', px: 2 }}>
          <Typography sx={{ color: tokens.muted, fontSize: 13, mb: '16px' }}>
            هنوز آزمونی کامل نکرده‌ای که نتیجه‌ای داشته باشد.
          </Typography>
          <PrimaryButton onClick={() => nav('/app/roadmap')}>نقشه‌های راه</PrimaryButton>
        </Box>
      </Box>
    )
  }

  const { score, correct, total } = state
  const message =
    score >= 80 ? 'عالی بود! تسلط خوبی روی این مرحله داری.'
      : score >= 50 ? 'خوب بود؛ با یک مرور دوباره کامل‌ترش می‌کنی.'
        : 'اشکالی نداره — درس را یک بار دیگر مرور کن و دوباره امتحان بده.'

  return (
    <Box className="ta-stagger">
      <BackHeader title="نتیجه آزمون" subtitle="آزمون این مرحله" onBack={() => nav('/app/home')} />

      {/* Score */}
      <Box sx={{ textAlign: 'center' }}>
        <Typography component="h1" sx={{ m: '7px 0 17px', fontSize: 22, fontWeight: 800 }}>
          نتیجه آزمون <Box component="span" aria-hidden="true">🎉</Box>
        </Typography>
        <Box
          sx={{
            width: 190, height: 190, m: '0 auto 14px', borderRadius: '50%',
            display: 'grid', placeItems: 'center', position: 'relative',
            background: `conic-gradient(#0f766e 0 ${score}%, ${tokens.aquaSoft} ${score}% 100%)`,
          }}
        >
          <Box aria-hidden="true" sx={{ position: 'absolute', inset: '13px', borderRadius: '50%', backgroundColor: tokens.bg }} />
          <Box sx={{ position: 'relative', zIndex: 1, textAlign: 'center' }}>
            <Typography component="strong" dir="ltr" sx={{ display: 'block', fontSize: 38, lineHeight: 1, color: '#0b5f59' }}>
              {toFa(score)}٪
            </Typography>
            <Typography component="span" sx={{ color: tokens.muted, fontSize: 11 }}>دقت شما</Typography>
          </Box>
        </Box>
        <Typography sx={{ textAlign: 'center', mb: '18px', color: tokens.navySoft, fontWeight: 700 }}>
          {toFa(correct)} پاسخ درست از {toFa(total)} سؤال
        </Typography>
      </Box>

      {/* Encouragement (derived from the real score, not fabricated analysis) */}
      <Card p="14px" sx={{ mb: 0, display: 'grid', gridTemplateColumns: '46px 1fr', gap: '10px', alignItems: 'center' }}>
        <RobotAvatar size={46} radius={15} />
        <Box>
          <Typography component="h2" sx={{ m: 0, color: '#0b5f59', fontSize: 12 }}>همدرس</Typography>
          <Typography sx={{ m: '2px 0 0', fontSize: 12, lineHeight: 1.8 }}>{message}</Typography>
        </Box>
      </Card>

      {/* Actions */}
      <Box sx={{ display: 'grid', gap: '9px', mt: '16px' }}>
        <PrimaryButton onClick={() => nav(-1)}>مرور دوباره</PrimaryButton>
        <SecondaryButton onClick={() => nav('/app/home')}>بازگشت به خانه</SecondaryButton>
      </Box>
    </Box>
  )
}
