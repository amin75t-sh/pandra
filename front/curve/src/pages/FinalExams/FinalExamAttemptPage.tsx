import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Box, Button, CircularProgress, Typography } from '@mui/material'
import { ApiError } from '../../shared/api/client'
import {
  finishAttempt, getAttempt, revealAnswer, saveScores, startChapterAttempt, startExamAttempt,
  type FinalExamAttempt,
} from '../../shared/api/finalExamApi'
import { attemptProgress, canReveal, formatScore } from '../../shared/api/finalExamMappers'
import { tokens, radii } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { ExamTimer } from './components/ExamTimer'
import { QuestionCard } from './components/QuestionCard'

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.')

/** One page for both modes: a timed whole exam, or a chapter drill. */
export function FinalExamAttemptPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const [attempt, setAttempt] = useState<FinalExamAttempt | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let alive = true
    setAttempt(null); setError(null)
    getAttempt(id).then((a) => alive && setAttempt(a)).catch((e) => alive && setError(message(e)))
    return () => { alive = false }
  }, [id])

  const run = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    try { await fn() } catch (e) {
      // 402 already opened the upgrade sheet (client.ts); nothing to add here.
      if (!(e instanceof ApiError && e.status === 402)) setError(message(e))
    } finally { setBusy(false) }
  }, [])

  if (error && !attempt) return <Typography sx={{ p: '16px', color: tokens.error }}>{error}</Typography>
  if (!attempt) return <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 240 }}><CircularProgress /></Box>

  const progress = attemptProgress(attempt)
  const duration = attempt.durationMinutes ?? 0
  const revealOpen = canReveal(attempt)
  const title = attempt.mode === 'exam'
    ? `${attempt.titleFa} — ${attempt.sessionLabel ?? ''}`
    : `${attempt.titleFa} — فصل ${toFa(attempt.chapter ?? 0)}`

  const reveal = (qid: string) => run(async () => {
    const answer = await revealAnswer(attempt.id, qid)
    setAttempt((a) => a && { ...a, questions: a.questions.map((q) => (q.id === qid ? { ...q, revealed: true, answer } : q)) })
  })
  const score = (qid: string, s: number) => run(async () => setAttempt(await saveScores(attempt.id, { [qid]: s })))
  const finish = () => run(async () => setAttempt(await finishAttempt(attempt.id)))
  const again = () => run(async () => {
    const next = attempt.mode === 'exam' && attempt.examId
      ? await startExamAttempt(attempt.examId)
      : await startChapterAttempt(attempt.subject, attempt.chapter ?? 1)
    nav(`/app/final-exams/attempts/${next.id}`, { replace: true })
  })

  return (
    <Box sx={{ px: '16px', pt: '12px' }}>
      <Box sx={{ position: 'sticky', top: 0, zIndex: 1, py: '10px', backgroundColor: tokens.bg, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
        <Box sx={{ minWidth: 0 }}>
          <Typography component="h1" sx={{ m: 0, fontSize: 15, fontWeight: 800, color: tokens.fg }}>{title}</Typography>
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>
            {toFa(progress.total)} سؤال · {toFa(progress.scored)} نمره داده شده
          </Typography>
        </Box>
        {attempt.mode === 'exam' && !attempt.finishedAt && duration > 0 && (
          <ExamTimer startedAt={attempt.startedAt} durationMinutes={duration} />
        )}
      </Box>

      {attempt.mode === 'exam' && !attempt.finishedAt && (
        <Typography sx={{ fontSize: 12.5, color: tokens.muted, mb: '12px' }}>
          جواب‌ها را روی کاغذ بنویس. وقتی تمام شد «پایان امتحان» را بزن تا پاسخ رسمی هر سؤال باز شود.
        </Typography>
      )}

      {attempt.gradedAt && (
        <Box sx={{ p: '14px', mb: '12px', borderRadius: `${radii.md}px`, backgroundColor: tokens.accentPale, textAlign: 'center' }}>
          <Typography sx={{ fontSize: 13, color: tokens.accentStrong }}>نمرهٔ تو</Typography>
          <Typography sx={{ fontSize: 28, fontWeight: 900, color: tokens.accentStrong }}>
            {toFa(formatScore(attempt.totalScore))} از {toFa(formatScore(attempt.maxTotal))}
          </Typography>
          <Box component="ul" sx={{ listStyle: 'none', m: '10px 0 0', p: 0, fontSize: 12.5, color: tokens.accentStrong, textAlign: 'start' }}>
            {attempt.questions.filter((q) => !q.underReview).map((q) => (
              <li key={q.id}>
                سؤال {toFa(q.label)}: {toFa(formatScore(q.selfScore ?? 0))} از {toFa(formatScore(q.maxScore))}
              </li>
            ))}
          </Box>
          <Button variant="contained" disabled={busy} onClick={again} sx={{ mt: '8px' }}>دوباره</Button>
        </Box>
      )}

      {error && <Typography sx={{ color: tokens.error, fontSize: 13, mb: '8px' }}>{error}</Typography>}

      {attempt.questions.map((q) => (
        <QuestionCard key={q.id} attemptId={attempt.id} question={q} canReveal={revealOpen} busy={busy}
          onReveal={() => reveal(q.id)} onScore={(s) => score(q.id, s)} />
      ))}

      {attempt.mode === 'exam' && !attempt.finishedAt && (
        <Button fullWidth variant="contained" disabled={busy} onClick={finish} sx={{ my: '16px' }}>
          پایان امتحان
        </Button>
      )}
    </Box>
  )
}
