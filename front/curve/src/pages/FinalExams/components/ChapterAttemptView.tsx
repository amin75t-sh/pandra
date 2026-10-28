import { useCallback, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Typography } from '@mui/material'
import { ApiError } from '../../../shared/api/client'
import {
  revealAnswer, saveScores, startChapterAttempt, type FinalExamAttempt,
} from '../../../shared/api/finalExamApi'
import { attemptProgress, formatScore } from '../../../shared/api/finalExamMappers'
import { BackHeader } from '../../../shared/components/AppHeader'
import { tokens, radii } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'
import { QuestionCard } from './QuestionCard'

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.')

/** A chapter drill: no clock, every question revealed on its own. */
export function ChapterAttemptView({ attempt, onChange }: {
  attempt: FinalExamAttempt
  onChange: (a: FinalExamAttempt) => void
}) {
  const nav = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const run = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    try { await fn() } catch (e) {
      // 402 already opened the upgrade sheet (client.ts); nothing to add here.
      if (!(e instanceof ApiError && e.status === 402)) setError(message(e))
    } finally { setBusy(false) }
  }, [])

  const progress = attemptProgress(attempt)
  const reveal = (qid: string) => run(async () => {
    const answer = await revealAnswer(attempt.id, qid)
    onChange({ ...attempt, questions: attempt.questions.map((q) => (q.id === qid ? { ...q, revealed: true, answer } : q)) })
  })
  const score = (qid: string, s: number) => run(async () => onChange(await saveScores(attempt.id, { [qid]: s })))
  const again = () => run(async () => {
    const next = await startChapterAttempt(attempt.subject, attempt.chapter ?? 1)
    nav(`/app/final-exams/attempts/${next.id}`, { replace: true })
  })

  return (
    <Box sx={{ pb: '32px' }}>
      <BackHeader title={`${attempt.titleFa} — فصل ${toFa(attempt.chapter ?? 0)}`}
        subtitle={`${toFa(progress.total)} سؤال · ${toFa(progress.scored)} نمره داده شده`}
        onBack={() => nav('/app/final-exams')} />

      {attempt.gradedAt && (
        <Box sx={{ p: '14px', mb: '12px', borderRadius: `${radii.md}px`, backgroundColor: tokens.accentPale, textAlign: 'center' }}>
          <Typography sx={{ fontSize: 13, color: tokens.accentStrong }}>نمرهٔ تو</Typography>
          <Typography sx={{ fontSize: 28, fontWeight: 900, color: tokens.accentStrong }}>
            {toFa(formatScore(attempt.totalScore))} از {toFa(formatScore(attempt.maxTotal))}
          </Typography>
          <Button variant="contained" disabled={busy} onClick={again} sx={{ mt: '8px' }}>یک دور دیگر</Button>
        </Box>
      )}

      {error && <Typography role="alert" sx={{ color: tokens.error, fontSize: 13, mb: '8px' }}>{error}</Typography>}

      {attempt.questions.map((q) => (
        <QuestionCard key={q.id} attemptId={attempt.id} question={q} canReveal busy={busy}
          onReveal={() => reveal(q.id)} onScore={(s) => score(q.id, s)} />
      ))}
    </Box>
  )
}
