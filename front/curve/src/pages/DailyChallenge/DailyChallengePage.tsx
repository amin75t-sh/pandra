import { useCallback, useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, radii } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { PrimaryButton } from '../../shared/components/Buttons'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useUserProgress } from '../../shared/context/ProgressProvider'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { getDailyChallenge, answerDailyChallenge } from '../../shared/api/dailyChallengeApi'
import type { DailyChallenge, DailyChallengeAnswerResult } from '../../shared/api/dailyChallengeApi'
import { errorMessage } from '../../shared/api/client'
import { toFa } from '../../utils/faDigits'
import pandaCoin from '../../assets/panda-coin.png'

type Phase = 'loading' | 'unavailable' | 'ready' | 'done' | 'error'

/** First item the learner hasn't answered yet, or -1 if every item is answered. */
function firstUnansweredIndex(challenge: DailyChallenge): number {
  return challenge.items.findIndex((item) => !item.answered)
}

export function DailyChallengePage() {
  const nav = useNavigate()
  const { applyAward } = useUserProgress()
  useDocumentTitle('چالش روزانه')

  const [phase, setPhase] = useState<Phase>('loading')
  const [error, setError] = useState<string | null>(null)
  const [challenge, setChallenge] = useState<DailyChallenge | null>(null)
  const [index, setIndex] = useState(0)
  const [selected, setSelected] = useState<number | null>(null)
  const [result, setResult] = useState<DailyChallengeAnswerResult | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const load = useCallback(async () => {
    setPhase('loading')
    setError(null)
    try {
      const c = await getDailyChallenge()
      setChallenge(c)
      if (!c.available) {
        setPhase('unavailable')
        return
      }
      const next = firstUnansweredIndex(c)
      if (next === -1) {
        setPhase('done')
        return
      }
      setIndex(next)
      setSelected(null)
      setResult(null)
      setPhase('ready')
    } catch (e) {
      setError(errorMessage(e, 'دریافت چالش روزانه ناموفق بود.'))
      setPhase('error')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function submit() {
    if (selected === null || !challenge?.id || submitting) return
    setSubmitting(true)
    try {
      const res = await answerDailyChallenge(challenge.id, index, selected)
      res.awards.forEach(applyAward)
      setResult(res)
    } catch (e) {
      setError(errorMessage(e, 'ثبت پاسخ ناموفق بود.'))
    } finally {
      setSubmitting(false)
    }
  }

  function next() {
    if (result?.completed) {
      setPhase('done')
      return
    }
    setIndex((i) => i + 1)
    setSelected(null)
    setResult(null)
  }

  if (phase === 'loading') {
    return (
      <Box className="ta-stagger" sx={{ pb: '180px' }}>
        <BackHeader title="چالش روزانه" onBack={() => nav('/app/home')} />
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '40px' }}>
          در حال بارگذاری…
        </Typography>
      </Box>
    )
  }

  if (phase === 'error') {
    return (
      <Box className="ta-stagger" sx={{ pb: '180px' }}>
        <BackHeader title="چالش روزانه" onBack={() => nav('/app/home')} />
        <Box sx={{ textAlign: 'center', mt: '40px' }}>
          <Typography sx={{ color: tokens.muted, fontSize: 13, mb: '12px' }}>{error}</Typography>
          <PrimaryButton onClick={() => void load()}>تلاش دوباره</PrimaryButton>
        </Box>
      </Box>
    )
  }

  if (phase === 'unavailable') {
    return (
      <Box className="ta-stagger" sx={{ pb: '180px' }}>
        <BackHeader title="چالش روزانه" onBack={() => nav('/app/home')} />
        <Box sx={{ textAlign: 'center', mt: '40px', px: 2 }}>
          <AppIcon name="flame" sx={{ '& svg': { width: 36, height: 36, color: tokens.accentMuted } }} />
          <Typography sx={{ fontSize: 15, fontWeight: 700, mt: '12px', mb: '6px' }}>
            هنوز چالش امروزت آماده نشده
          </Typography>
          <Typography sx={{ color: tokens.muted, fontSize: 12.5 }}>
            چالش هر روز صبح ساخته می‌شود؛ کمی بعد دوباره سر بزن.
          </Typography>
        </Box>
      </Box>
    )
  }

  if (phase === 'done') {
    return (
      <Box className="ta-stagger" sx={{ pb: '180px' }}>
        <BackHeader title="چالش روزانه" onBack={() => nav('/app/home')} />
        <Box sx={{ textAlign: 'center', mt: '32px', px: 2 }}>
          <Box component="img" src={pandaCoin} alt="" sx={{ width: 56, height: 56, borderRadius: '50%' }} />
          <Typography sx={{ fontSize: 16, fontWeight: 800, mt: '14px', mb: '6px' }}>
            چالش امروز تمام شد!
          </Typography>
          <Typography sx={{ color: tokens.muted, fontSize: 12.5, mb: '20px' }}>
            فردا یک چالش تازه منتظرت است.
          </Typography>
          <PrimaryButton onClick={() => nav('/app/home')}>بازگشت به خانه</PrimaryButton>
        </Box>
      </Box>
    )
  }

  // phase === 'ready'
  const item = challenge?.items[index]
  if (!item) return null
  const total = challenge?.items.length ?? 3
  const answered = result !== null

  return (
    <Box className="ta-stagger" sx={{ pb: '180px' }}>
      <BackHeader
        title="چالش روزانه"
        subtitle={`سؤال ${toFa(index + 1)} از ${toFa(total)}`}
        onBack={() => nav('/app/home')}
      />

      <Card
        sx={{
          display: 'flex',
          flexDirection: 'column',
          gap: '14px',
          p: '16px',
          border: `1px solid ${tokens.border}`,
          borderRadius: `${radii.md}px`,
        }}
      >
        {item.source === 'weak_topic' && (
          <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: '6px', alignSelf: 'flex-start', px: '10px', py: '4px', borderRadius: '9999px', backgroundColor: tokens.aquaSoft, color: tokens.accent, fontSize: 11, fontWeight: 700 }}>
            <AppIcon name="target" sx={{ '& svg': { width: 13, height: 13 } }} />
            مرور اشتباه قبلی
          </Box>
        )}

        <Typography sx={{ fontSize: 14.5, fontWeight: 700, lineHeight: '22px', color: tokens.fg }}>
          {item.question}
        </Typography>

        <Box sx={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {item.options.map((opt, i) => {
            const isSelected = selected === i
            const isCorrectChoice = answered && result?.correctIndex === i
            const isWrongPick = answered && isSelected && !result?.correct
            const borderColor = isCorrectChoice
              ? tokens.accent
              : isWrongPick
                ? '#d9534f'
                : isSelected
                  ? tokens.accent
                  : tokens.border
            return (
              <Box
                key={i}
                role="button"
                tabIndex={answered ? -1 : 0}
                onClick={() => { if (!answered) setSelected(i) }}
                onKeyDown={(e) => {
                  if (answered) return
                  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelected(i) }
                }}
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '10px',
                  minHeight: 44,
                  px: '12px',
                  borderRadius: '12px',
                  border: `1.5px solid ${borderColor}`,
                  backgroundColor: isCorrectChoice ? tokens.aquaSoft : 'transparent',
                  cursor: answered ? 'default' : 'pointer',
                  outline: 'none',
                }}
              >
                <Typography sx={{ fontSize: 13, lineHeight: '20px', color: tokens.fg, flex: 1 }}>
                  {opt}
                </Typography>
                {isCorrectChoice && (
                  <AppIcon name="correct" sx={{ '& svg': { width: 16, height: 16, color: tokens.accent } }} />
                )}
              </Box>
            )
          })}
        </Box>

        {answered && result?.explanation && (
          <Typography sx={{ fontSize: 12, lineHeight: '19px', color: tokens.muted }}>
            {result.explanation}
          </Typography>
        )}
      </Card>

      <Box sx={{ mt: '16px' }}>
        {!answered ? (
          <PrimaryButton disabled={selected === null || submitting} onClick={() => void submit()}>
            {submitting ? 'در حال ثبت…' : 'ثبت پاسخ'}
          </PrimaryButton>
        ) : (
          <PrimaryButton onClick={next}>
            {result?.completed ? 'مشاهدهٔ جایزه' : 'سؤال بعدی'}
          </PrimaryButton>
        )}
      </Box>
    </Box>
  )
}
