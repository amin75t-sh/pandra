import { useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { IconButton } from '../../shared/components/IconButton'
import { PrimaryButton } from '../../shared/components/Buttons'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useToast } from '../../shared/components/Toast'
import { toFa } from '../../utils/faDigits'
import { xpGain } from '../../utils/format'
import { quizQuestion } from '../../shared/data/mockData'
import type { QuizAnswer } from '../../shared/data/mockData'

type Phase = 'selecting' | 'answered'

/**
 * Smart quiz — one-question demo with client-side scoring. Select an answer,
 * submit, see correct/incorrect feedback + XP, then "next" routes to result.
 */
export function QuizPage() {
  const nav = useNavigate()
  const toast = useToast()
  const [selected, setSelected] = useState<QuizAnswer['letter'] | null>(null)
  const [phase, setPhase] = useState<Phase>('selecting')

  const answered = phase === 'answered'
  const isCorrect = answered && selected === quizQuestion.correctLetter

  function submit() {
    if (answered) {
      nav('/app/result')
      return
    }
    if (!selected) {
      toast.show('لطفاً یک گزینه انتخاب کنید')
      return
    }
    setPhase('answered')
  }

  function answerState(letter: QuizAnswer['letter']): 'idle' | 'selected' | 'correct' | 'incorrect' {
    if (!answered) return selected === letter ? 'selected' : 'idle'
    if (letter === quizQuestion.correctLetter) return 'correct'
    if (letter === selected) return 'incorrect'
    return 'idle'
  }

  const borderFor: Record<string, string> = {
    idle: tokens.border,
    selected: '#0f766e',
    correct: '#16a34a',
    incorrect: '#dc2626',
  }
  const bgFor: Record<string, string> = {
    idle: '#ffffff',
    selected: tokens.aquaPale,
    correct: 'rgba(22,163,74,0.08)',
    incorrect: tokens.dangerSoft,
  }

  return (
    <Box className="ta-quiz-shell" sx={{ pb: '180px' }}>
      {/* Header */}
      <Box
        className="ta-quiz-header"
        sx={{ display: 'grid', gridTemplateColumns: '48px 1fr 48px', gap: '8px', alignItems: 'center', mb: '16px' }}
      >
        <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={() => nav(-1)} />
        <Box sx={{ textAlign: 'center' }}>
          <Typography component="span" sx={{ display: 'block', fontSize: 13, fontWeight: 700 }}>
            {quizQuestion.topic}
          </Typography>
          <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: '5px', mt: '3px', fontSize: 10, color: tokens.muted }}>
            <Box component="span" sx={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: '#d97706' }} />
            {quizQuestion.difficulty}
          </Box>
        </Box>
        <IconButton icon="book" aria-label="راهنما" onClick={() => toast.show('راهنما')} />
      </Box>

      {/* Progress (dots + stats) */}
      <Box className="ta-quiz-progress" sx={{ mb: '18px' }}>
        <Box className="ta-step-dots" sx={{ display: 'flex', justifyContent: 'center', gap: '6px', mb: '12px' }}>
          {Array.from({ length: quizQuestion.total }).map((_, n) => {
            const idx = n + 1
            const state =
              idx < quizQuestion.currentIndex ? 'done' : idx === quizQuestion.currentIndex ? (answered ? 'done' : 'current') : ''
            return (
              <Box
                key={idx}
                sx={{
                  width: 24,
                  height: 5,
                  borderRadius: '99px',
                  backgroundColor: state === 'done' ? '#16a34a' : state === 'current' ? '#0f766e' : tokens.border,
                  transform: state === 'current' ? 'scaleY(1.3)' : undefined,
                  transition: 'background .25s ease, transform .25s ease',
                }}
              />
            )
          })}
        </Box>
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            p: '10px 14px',
            borderRadius: '14px',
            backgroundColor: 'rgba(255,255,255,0.92)',
            border: `1px solid ${tokens.border}`,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '5px', fontSize: 13, fontWeight: 700 }}>
            <Box sx={{ width: 20, height: 20, borderRadius: '6px', display: 'grid', placeItems: 'center', backgroundColor: 'rgba(22,163,74,0.15)', color: '#16a34a' }}>
              <AppIcon name="check" sx={{ '& svg': { width: 13, height: 13 } }} />
            </Box>
            {toFa(quizQuestion.correctSoFar)}
          </Box>
          <Typography sx={{ fontSize: 13, fontWeight: 800 }}>
            سؤال {toFa(quizQuestion.currentIndex)} از {toFa(quizQuestion.total)}
          </Typography>
          <Box dir="ltr" sx={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
            <AppIcon name="focus" sx={{ color: '#0f766e', '& svg': { width: 16, height: 16 } }} />
            <Typography sx={{ fontSize: 14, fontWeight: 800, fontVariantNumeric: 'tabular-nums', color: tokens.navySoft }}>
              08:45
            </Typography>
          </Box>
        </Box>
      </Box>

      {/* Question */}
      <Box
        className="ta-question-card"
        sx={{
          position: 'relative',
          overflow: 'hidden',
          p: '22px 18px',
          textAlign: 'center',
          mb: '16px',
          borderRadius: '18px',
          border: `1px solid ${tokens.border}`,
          backgroundColor: '#ffffff',
        }}
      >
        <Box
          aria-hidden="true"
          sx={{ position: 'absolute', top: '-40px', insetInlineEnd: '-40px', width: 100, height: 100, borderRadius: '50%', backgroundColor: 'rgba(45,212,191,0.12)' }}
        />
        <Box
          className="ta-question-number"
          sx={{
            display: 'inline-block',
            px: '12px',
            py: '5px',
            borderRadius: '99px',
            backgroundColor: tokens.aquaSoft,
            color: '#0b5f59',
            fontSize: 11,
            fontWeight: 700,
            mb: '12px',
          }}
        >
          {quizQuestion.number}
        </Box>
        <Typography component="h1" sx={{ m: '0 0 14px', fontSize: 18, fontWeight: 800, lineHeight: 1.45 }}>
          {quizQuestion.text}
        </Typography>
        <Box className="ta-question-body" sx={{ position: 'relative', zIndex: 1 }}>
          <Typography component="p" sx={{ m: 0, fontSize: 16, lineHeight: 2, fontWeight: 600 }}>
            {quizQuestion.preamble}
          </Typography>
          <Box
            component="p"
            className="ta-equation-highlight"
            sx={{
              mt: '8px',
              p: '10px 16px',
              borderRadius: '12px',
              backgroundColor: '#ffffff',
              border: '1px solid rgba(15,118,110,0.25)',
              fontSize: 18,
              fontWeight: 600,
            }}
          >
            <Box component="span" dir="ltr" sx={{ display: 'inline-block', fontFamily: 'ui-rounded, "SF Pro Rounded", inherit' }}>
              {quizQuestion.prompt}
            </Box>
          </Box>
        </Box>
      </Box>

      {/* Answers */}
      <Box className="ta-answers" sx={{ display: 'grid', gap: '10px' }}>
        {quizQuestion.answers.map((a) => {
          const st = answerState(a.letter)
          return (
            <Box
              key={a.letter}
              component="button"
              type="button"
              disabled={answered}
              onClick={() => setSelected(a.letter)}
              data-answer={a.letter}
              sx={{
                width: '100%',
                minHeight: 62,
                p: '12px 15px',
                display: 'grid',
                gridTemplateColumns: '32px 1fr 26px',
                alignItems: 'center',
                gap: '10px',
                textAlign: 'start',
                cursor: answered ? 'default' : 'pointer',
                border: `${st === 'idle' ? '1.5px' : '2px'} solid ${borderFor[st]}`,
                borderRadius: '18px',
                backgroundColor: bgFor[st],
                boxShadow: 'none',
                color: tokens.fg,
                transition: 'all .2s ease',
              }}
            >
              <Box
                dir="ltr"
                sx={{
                  width: 32,
                  height: 32,
                  borderRadius: '10px',
                  display: 'grid',
                  placeItems: 'center',
                  backgroundColor:
                    st === 'selected' ? '#0f766e' : st === 'correct' ? '#16a34a' : st === 'incorrect' ? '#dc2626' : tokens.aquaPale,
                  color: st === 'idle' ? tokens.muted : '#ffffff',
                  fontSize: 14,
                  fontWeight: 800,
                  transition: 'all .2s ease',
                }}
              >
                {a.letter}
              </Box>
              <Typography component="strong" dir="ltr" sx={{ fontSize: 15, fontFamily: 'ui-rounded, "SF Pro Rounded", inherit' }}>
                {a.text}
              </Typography>
              <Box sx={{ color: st === 'correct' ? '#16a34a' : '#0b5f59', opacity: st === 'selected' || st === 'correct' ? 1 : 0, transition: 'opacity .2s ease' }}>
                <AppIcon name="check" sx={{ '& svg': { width: 20, height: 20 } }} />
              </Box>
            </Box>
          )
        })}
      </Box>

      {/* Feedback toast (in-content) */}
      {answered && (
        <Box
          role="status"
          className={`ta-quiz-feedback ${isCorrect ? '' : 'incorrect'}`}
          sx={{
            mt: '16px',
            display: 'flex',
            alignItems: 'center',
            gap: '10px',
            p: '12px 16px',
            borderRadius: '16px',
            backgroundColor: '#ffffff',
            border: `1px solid ${isCorrect ? 'rgba(22,163,74,0.35)' : 'rgba(220,38,38,0.35)'}`,
            animation: 'ta-rise .3s ease both',
          }}
        >
          <Box
            sx={{
              width: 28,
              height: 28,
              borderRadius: '50%',
              display: 'grid',
              placeItems: 'center',
              backgroundColor: isCorrect ? 'rgba(22,163,74,0.15)' : 'rgba(220,38,38,0.15)',
              color: isCorrect ? '#16a34a' : '#dc2626',
            }}
          >
            <AppIcon name={isCorrect ? 'correct' : 'target'} sx={{ '& svg': { width: 16, height: 16 } }} />
          </Box>
          <Typography sx={{ fontSize: 13, fontWeight: 700 }}>
            {isCorrect ? 'آفرین! پاسخ درست است.' : `پاسخ درست گزینه ${quizQuestion.correctLetter} بود.`}
          </Typography>
        </Box>
      )}

      {/* Footer (XP preview + submit) */}
      <Box
        className="ta-quiz-footer"
        sx={{
          position: 'fixed',
          insetInlineStart: '50%',
          transform: 'translateX(-50%)',
          bottom: '100px',
          width: 'min(100% - 36px, 394px)',
          display: 'flex',
          flexDirection: 'column',
          gap: '10px',
          zIndex: 20,
        }}
      >
        <Box
          className="ta-xp-preview"
          sx={{
            alignSelf: 'center',
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            px: '16px',
            py: '8px',
            borderRadius: '99px',
            border: '1px solid',
            borderColor: isCorrect ? 'rgba(22,163,74,0.25)' : tokens.border,
            backgroundColor: isCorrect ? 'linear-gradient(135deg,#16a34a,#2dd4bf)' : tokens.aquaSoft,
            color: isCorrect ? '#ffffff' : tokens.muted,
            fontSize: 13,
            fontWeight: 800,
            transition: 'all .25s ease',
          }}
        >
          <AppIcon name={isCorrect ? 'bolt' : 'book'} sx={{ display: 'flex', '& svg': { width: 16, height: 16 } }} />
          {isCorrect ? `${xpGain(quizQuestion.xpReward)} دریافت شد!` : 'مرور کن و دوباره تلاش کن'}
        </Box>
        <PrimaryButton startIcon={<AppIcon name={answered ? 'check' : 'focus'} sx={{ '& svg': { width: 19, height: 19 } }} />} onClick={submit}>
          {answered ? 'سؤال بعدی' : 'ثبت پاسخ'}
        </PrimaryButton>
      </Box>

      {/* Hints */}
      <Box className="ta-quiz-hints" sx={{ display: 'flex', gap: '8px', mt: '18px' }}>
        <Box
          component="button"
          type="button"
          onClick={() => toast.show('راهنمایی: تابع ترکیبی یعنی g(x) را در f قرار می‌دهیم')}
          sx={{
            flex: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '7px',
            minHeight: 44,
            border: `1px solid ${tokens.border}`,
            borderRadius: '14px',
            backgroundColor: 'rgba(255,255,255,0.90)',
            color: tokens.muted,
            fontSize: 11,
            fontWeight: 600,
            cursor: 'pointer',
            boxShadow: 'none',
          }}
        >
          <AppIcon name="robot" sx={{ '& svg': { width: 18, height: 18 } }} />
          <span>راهنمایی AI</span>
        </Box>
        <Box
          component="button"
          type="button"
          onClick={() => toast.show('این سؤال از آزمون‌های سال گذشته است')}
          sx={{
            flex: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '7px',
            minHeight: 44,
            border: `1px solid ${tokens.border}`,
            borderRadius: '14px',
            backgroundColor: 'rgba(255,255,255,0.90)',
            color: tokens.muted,
            fontSize: 11,
            fontWeight: 600,
            cursor: 'pointer',
            boxShadow: 'none',
          }}
        >
          <AppIcon name="book" sx={{ '& svg': { width: 18, height: 18 } }} />
          <span>منبع سؤال</span>
        </Box>
      </Box>
    </Box>
  )
}
