import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { IconButton } from '../../shared/components/IconButton'
import { PrimaryButton } from '../../shared/components/Buttons'
import { GeneratingLoader } from '../../shared/components/GeneratingLoader'
import { MarkdownText } from '../../shared/components/MarkdownText'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useToast } from '../../shared/components/Toast'
import { toFa } from '../../utils/faDigits'
import { generateNodeQuiz } from '../../shared/api/quizApi'
import type { Quiz } from '../../shared/api/quizApi'
import { answerQuizQuestion } from '../../shared/api/progressApi'
import { recordQuizResult } from '../../shared/api/accountApi'
import { useUserProgress } from '../../shared/context/ProgressProvider'
import { errorMessage } from '../../shared/api/client'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'

type Phase = 'loading' | 'ready' | 'error' | 'prompt' | 'empty'
type AnswerState = 'idle' | 'selected' | 'correct' | 'incorrect'

const LETTERS = ['A', 'B', 'C', 'D', 'E', 'F']

/**
 * Per-node quiz — a real, textbook-grounded multiple-choice quiz generated for a
 * roadmap node (via /app/quiz?roadmap=…&node=…). One question at a time with
 * client-side scoring; on the last question routes to the result screen.
 */
export function QuizPage() {
  const nav = useNavigate()
  const toast = useToast()
  const { applyAward } = useUserProgress()
  const [params] = useSearchParams()
  const roadmapId = params.get('roadmap')
  const nodeId = params.get('node')

  const [quiz, setQuiz] = useState<Quiz | null>(null)
  const [phase, setPhase] = useState<Phase>('loading')
  const [error, setError] = useState<string | null>(null)
  const [i, setI] = useState(0)
  const [picked, setPicked] = useState<number | null>(null)
  const [answered, setAnswered] = useState(false)
  const [correctSoFar, setCorrectSoFar] = useState(0)
  const [finishing, setFinishing] = useState(false)
  // Wall-clock length of the run, recorded with the result.
  const startedAt = useRef<number>(Date.now())

  useDocumentTitle('آزمون')

  const load = useCallback(async () => {
    if (!roadmapId || !nodeId) {
      setPhase('prompt')
      return
    }
    setPhase('loading')
    setError(null)
    setI(0)
    setPicked(null)
    setAnswered(false)
    setCorrectSoFar(0)
    try {
      const q = await generateNodeQuiz(roadmapId, nodeId)
      setQuiz(q)
      setPhase(q.questions.length === 0 ? 'empty' : 'ready')
    } catch (e) {
      setError(errorMessage(e, 'ساخت آزمون ناموفق بود.'))
      setPhase('error')
    }
  }, [roadmapId, nodeId])

  useEffect(() => {
    void load()
  }, [load])

  const q = quiz?.questions[i]
  const isCorrect = answered && q != null && picked === q.correct_index

  // Per-question outcomes, kept only to summarise the run when it finishes —
  // real weak/strong topics derived from what was actually missed, not
  // fabricated. Short-labelled (first few words) so the result screen can show
  // them as chips rather than full question text.
  const outcomes = useRef<{ label: string; correct: boolean }[]>([])

  function shortLabel(question: string): string {
    const words = question.trim().split(/\s+/)
    return words.length > 6 ? `${words.slice(0, 6).join(' ')}…` : question
  }

  async function submit() {
    if (!quiz || !q) return
    if (!answered) {
      if (picked === null) {
        toast.show('لطفاً یک گزینه انتخاب کنید')
        return
      }
      const correct = picked === q.correct_index
      if (correct) setCorrectSoFar((c) => c + 1)
      outcomes.current.push({ label: shortLabel(q.question), correct })
      setAnswered(true)
      // Server grades the answer and awards XP; the client's correctness display
      // is cosmetic. Best-effort — a failed award never blocks the quiz.
      if (roadmapId && nodeId) {
        try {
          const res = await answerQuizQuestion(roadmapId, nodeId, i, picked)
          res.awards.forEach(applyAward)
        } catch { /* ignore: XP is non-blocking */ }
      }
      return
    }
    const isLast = i === quiz.questions.length - 1
    if (isLast) {
      if (finishing) return
      setFinishing(true)
      const total = quiz.questions.length
      const correct = correctSoFar // already includes the current question
      const localScore = Math.round((correct / total) * 100)
      const weaknesses = outcomes.current.filter((o) => !o.correct).map((o) => o.label).slice(0, 4)
      const strengths = outcomes.current.filter((o) => o.correct).map((o) => o.label).slice(0, 4)
      const durationSeconds = Math.round((Date.now() - startedAt.current) / 1000)
      try {
        const result = await recordQuizResult({
          roadmapId: roadmapId ?? undefined,
          nodeId: nodeId ?? undefined,
          totalQuestions: total,
          correctCount: correct,
          durationSeconds,
          strengths,
          weaknesses,
        })
        nav('/app/result', { state: { ...result } })
      } catch (e) {
        // Persistence failed, but the student still finished the quiz — show
        // the result locally rather than stranding them on the last question.
        toast.show(errorMessage(e, 'ذخیرهٔ نتیجه ناموفق بود.'))
        nav('/app/result', {
          state: { score: localScore, correctCount: correct, totalQuestions: total, weaknesses, strengths },
        })
      } finally {
        setFinishing(false)
      }
      return
    }
    setI(i + 1)
    setPicked(null)
    setAnswered(false)
  }

  function answerState(k: number): AnswerState {
    if (!answered) return picked === k ? 'selected' : 'idle'
    if (q && k === q.correct_index) return 'correct'
    if (k === picked) return 'incorrect'
    return 'idle'
  }

  const borderFor: Record<AnswerState, string> = {
    idle: tokens.border,
    selected: '#0f766e',
    correct: '#16a34a',
    incorrect: '#dc2626',
  }
  const bgFor: Record<AnswerState, string> = {
    idle: '#ffffff',
    selected: tokens.aquaPale,
    correct: 'rgba(22,163,74,0.08)',
    incorrect: tokens.dangerSoft,
  }

  // ---- non-question phases --------------------------------------------------
  if (phase === 'loading') {
    return (
      <Box className="ta-quiz-shell" sx={{ minHeight: '70dvh', pb: '180px' }}>
        <Box sx={{ display: 'grid', gridTemplateColumns: '48px 1fr 48px', alignItems: 'center', mb: '24px' }}>
          <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={() => nav(-1)} />
          <Typography sx={{ textAlign: 'center', fontSize: 14, fontWeight: 700 }}>آزمون این مرحله</Typography>
          <Box />
        </Box>
        <GeneratingLoader
          title="در حال ساخت آزمون از روی کتاب"
          subtitle="از روی درس این مرحله چند پرسش می‌سازم؛ چند لحظه صبر کن."
          lines={4}
        />
      </Box>
    )
  }

  if (phase === 'prompt' || phase === 'empty' || phase === 'error') {
    return (
      <Box className="ta-quiz-shell" sx={{ pb: '180px' }}>
        <Box sx={{ display: 'grid', gridTemplateColumns: '48px 1fr 48px', alignItems: 'center', mb: '24px' }}>
          <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={() => nav(-1)} />
          <Typography sx={{ textAlign: 'center', fontSize: 14, fontWeight: 700 }}>آزمون این مرحله</Typography>
          <Box />
        </Box>
        <Box sx={{ textAlign: 'center', mt: '48px', px: 2 }}>
          {phase === 'prompt' && (
            <>
              <Typography sx={{ fontSize: 15, fontWeight: 700, mb: '6px' }}>ابتدا یک درس را باز کن</Typography>
              <Typography sx={{ color: tokens.muted, fontSize: 12, mb: '16px' }}>
                آزمون از روی مرحلهٔ درسی ساخته می‌شود. از صفحهٔ درس، «آزمون این مرحله» را بزن.
              </Typography>
              <PrimaryButton onClick={() => nav('/app/roadmap')}>نقشه‌های راه</PrimaryButton>
            </>
          )}
          {phase === 'empty' && (
            <>
              <Typography sx={{ fontSize: 15, fontWeight: 700, mb: '6px' }}>آزمونی ساخته نشد</Typography>
              <Typography sx={{ color: tokens.muted, fontSize: 12, mb: '16px' }}>
                برای این مرحله محتوای کافی در کتاب پیدا نشد. بعداً دوباره تلاش کن یا مرحلهٔ دیگری را باز کن.
              </Typography>
              <PrimaryButton onClick={() => nav(-1)}>بازگشت به درس</PrimaryButton>
            </>
          )}
          {phase === 'error' && (
            <>
              <Typography sx={{ color: tokens.muted, fontSize: 13, mb: '12px' }}>{error}</Typography>
              <PrimaryButton onClick={() => void load()}>تلاش دوباره</PrimaryButton>
            </>
          )}
        </Box>
      </Box>
    )
  }

  // ---- question phase -------------------------------------------------------
  if (!quiz || !q) return null
  const total = quiz.questions.length

  return (
    <Box className="ta-quiz-shell" sx={{ pb: '180px' }}>
      {/* Header */}
      <Box sx={{ display: 'grid', gridTemplateColumns: '48px 1fr 48px', gap: '8px', alignItems: 'center', mb: '16px' }}>
        <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={() => nav(-1)} />
        <Typography sx={{ textAlign: 'center', fontSize: 14, fontWeight: 700 }}>آزمون این مرحله</Typography>
        <Box />
      </Box>

      {/* Progress (dots + counter) */}
      <Box sx={{ mb: '18px' }}>
        <Box sx={{ display: 'flex', justifyContent: 'center', gap: '6px', mb: '12px' }}>
          {quiz.questions.map((_, n) => {
            const state = n < i || (n === i && answered) ? 'done' : n === i ? 'current' : ''
            return (
              <Box
                key={n}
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
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            p: '10px 14px', borderRadius: '14px', backgroundColor: 'rgba(255,255,255,0.92)',
            border: `1px solid ${tokens.border}`,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '5px', fontSize: 13, fontWeight: 700 }}>
            <Box sx={{ width: 20, height: 20, borderRadius: '6px', display: 'grid', placeItems: 'center', backgroundColor: 'rgba(22,163,74,0.15)', color: '#16a34a' }}>
              <AppIcon name="check" sx={{ '& svg': { width: 13, height: 13 } }} />
            </Box>
            {toFa(correctSoFar)}
          </Box>
          <Typography sx={{ fontSize: 13, fontWeight: 800 }}>
            سؤال {toFa(i + 1)} از {toFa(total)}
          </Typography>
        </Box>
      </Box>

      {/* Question */}
      <Box
        sx={{
          position: 'relative', overflow: 'hidden', p: '22px 18px', textAlign: 'center',
          mb: '16px', borderRadius: '18px', border: `1px solid ${tokens.border}`, backgroundColor: '#ffffff',
        }}
      >
        <Box
          aria-hidden="true"
          sx={{ position: 'absolute', top: '-40px', insetInlineEnd: '-40px', width: 100, height: 100, borderRadius: '50%', backgroundColor: 'rgba(45,212,191,0.12)' }}
        />
        <Box sx={{ display: 'inline-block', px: '12px', py: '5px', borderRadius: '99px', backgroundColor: tokens.aquaSoft, color: '#0b5f59', fontSize: 11, fontWeight: 700, mb: '12px' }}>
          سؤال {toFa(i + 1)}
        </Box>
        <MarkdownText component="h1" variant="heading" sx={{ m: 0, fontSize: 17, fontWeight: 800, lineHeight: 1.6, position: 'relative', zIndex: 1 }}>
          {q.question}
        </MarkdownText>
      </Box>

      {/* Answers */}
      <Box sx={{ display: 'grid', gap: '10px' }}>
        {q.options.map((opt, k) => {
          const st = answerState(k)
          return (
            <Box
              key={k}
              component="button"
              type="button"
              disabled={answered}
              onClick={() => setPicked(k)}
              sx={{
                width: '100%', minHeight: 60, p: '12px 15px', display: 'grid',
                gridTemplateColumns: '32px 1fr 26px', alignItems: 'center', gap: '10px',
                textAlign: 'start', cursor: answered ? 'default' : 'pointer',
                border: `${st === 'idle' ? '1.5px' : '2px'} solid ${borderFor[st]}`,
                borderRadius: '18px', backgroundColor: bgFor[st], boxShadow: 'none',
                color: tokens.fg, transition: 'all .2s ease',
              }}
            >
              <Box
                dir="ltr"
                sx={{
                  width: 32, height: 32, borderRadius: '10px', display: 'grid', placeItems: 'center',
                  backgroundColor: st === 'selected' ? '#0f766e' : st === 'correct' ? '#16a34a' : st === 'incorrect' ? '#dc2626' : tokens.aquaPale,
                  color: st === 'idle' ? tokens.muted : '#ffffff', fontSize: 14, fontWeight: 800, transition: 'all .2s ease',
                }}
              >
                {LETTERS[k]}
              </Box>
              <MarkdownText component="span" variant="inline" color="inherit" sx={{ fontSize: 15 }}>{opt}</MarkdownText>
              <Box sx={{ color: st === 'correct' ? '#16a34a' : '#0b5f59', opacity: st === 'selected' || st === 'correct' ? 1 : 0, transition: 'opacity .2s ease' }}>
                <AppIcon name="check" sx={{ '& svg': { width: 20, height: 20 } }} />
              </Box>
            </Box>
          )
        })}
      </Box>

      {/* Feedback + explanation */}
      {answered && (
        <Box
          role="status"
          sx={{
            mt: '16px', p: '12px 16px', borderRadius: '16px', backgroundColor: '#ffffff',
            border: `1px solid ${isCorrect ? 'rgba(22,163,74,0.35)' : 'rgba(220,38,38,0.35)'}`,
            animation: 'ta-rise .3s ease both',
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '10px', mb: q.explanation ? '8px' : 0 }}>
            <Box sx={{ width: 28, height: 28, borderRadius: '50%', display: 'grid', placeItems: 'center', backgroundColor: isCorrect ? 'rgba(22,163,74,0.15)' : 'rgba(220,38,38,0.15)', color: isCorrect ? '#16a34a' : '#dc2626' }}>
              <AppIcon name={isCorrect ? 'correct' : 'target'} sx={{ '& svg': { width: 16, height: 16 } }} />
            </Box>
            <Typography sx={{ fontSize: 13, fontWeight: 700 }}>
              {isCorrect ? 'آفرین! پاسخ درست است.' : `پاسخ درست گزینهٔ ${LETTERS[q.correct_index]} بود.`}
            </Typography>
          </Box>
          {q.explanation && (
            <MarkdownText variant="compact" color={tokens.navySoft} sx={{ fontSize: 12.5, lineHeight: 1.9 }}>
              {q.explanation}
            </MarkdownText>
          )}
        </Box>
      )}

      {/* Footer submit */}
      <Box
        sx={{
          position: 'fixed', insetInlineStart: '50%', transform: 'translateX(-50%)', bottom: '100px',
          width: 'min(100% - 36px, 394px)', zIndex: 20,
        }}
      >
        <PrimaryButton
          startIcon={<AppIcon name={answered ? 'check' : 'focus'} sx={{ '& svg': { width: 19, height: 19 } }} />}
          onClick={() => void submit()}
          disabled={finishing}
        >
          {finishing ? 'در حال ذخیره…' : !answered ? 'ثبت پاسخ' : i === total - 1 ? 'دیدن نتیجه' : 'سؤال بعدی'}
        </PrimaryButton>
      </Box>
    </Box>
  )
}
