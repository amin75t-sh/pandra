import { useCallback, useEffect, useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { PrimaryButton } from '../../shared/components/Buttons'
import { ErrorState } from '../../shared/components/ErrorState'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { errorMessage } from '../../shared/api/client'
import { startDiagnostic, submitDiagnostic } from '../../shared/api/adaptiveLearningApi'
import { diagnosticProgressLabel } from '../../shared/api/adaptiveLearningMappers'
import {
  clearDiagnosticProgress,
  getDiagnosticProgress,
  saveDiagnosticProgress,
} from '../../utils/storage'
import type { DiagnosticQuestionOut } from '../../shared/types/adaptiveLearning'
import { MarkdownText } from '../../shared/components/MarkdownText'

/** One question at a time, no correctness feedback between them. Progress is
 * persisted to sessionStorage on every answer — `diagnostic/start` is not
 * idempotent (it regenerates a fresh quiz), so a reload restores the
 * already-fetched questions/answers from there instead of starting over. */
export function DiagnosticPage() {
  const { id: sessionId = '' } = useParams()
  const nav = useNavigate()
  useDocumentTitle('آزمون تعیین سطح')

  const [diagnosticId, setDiagnosticId] = useState<string | null>(null)
  const [questions, setQuestions] = useState<DiagnosticQuestionOut[] | null>(null)
  const [answers, setAnswers] = useState<Record<string, unknown>>({})
  const [index, setIndex] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const cached = getDiagnosticProgress(sessionId)
      if (cached) {
        setDiagnosticId(cached.diagnosticId)
        setQuestions(cached.questions as DiagnosticQuestionOut[])
        setAnswers(cached.answers)
        const firstUnanswered = (cached.questions as DiagnosticQuestionOut[]).findIndex(
          (q) => !(q.id in cached.answers),
        )
        setIndex(firstUnanswered === -1 ? 0 : firstUnanswered)
        return
      }
      const diagnostic = await startDiagnostic(sessionId)
      setDiagnosticId(diagnostic.id)
      setQuestions(diagnostic.questions)
      saveDiagnosticProgress(sessionId, { diagnosticId: diagnostic.id, questions: diagnostic.questions, answers: {} })
    } catch (e: unknown) {
      setError(errorMessage(e, 'ساخت آزمون تعیین سطح ناموفق بود.'))
    } finally {
      setLoading(false)
    }
  }, [sessionId])

  useEffect(() => {
    void load()
  }, [load])

  const question = questions?.[index] ?? null
  const total = questions?.length ?? 0

  const answerAndAdvance = useCallback(
    (value: unknown) => {
      if (!question || !questions || !diagnosticId) return
      const nextAnswers = { ...answers, [question.id]: value }
      setAnswers(nextAnswers)
      saveDiagnosticProgress(sessionId, { diagnosticId, questions, answers: nextAnswers })

      if (index + 1 < questions.length) {
        setIndex(index + 1)
        return
      }
      // last question — submit everything
      setSubmitting(true)
      setError(null)
      const payload = { answers: questions.map((q) => ({ question_id: q.id, answer: nextAnswers[q.id] ?? null })) }
      submitDiagnostic(sessionId, payload)
        .then(() => {
          clearDiagnosticProgress(sessionId)
          nav(`/app/learn/${sessionId}/roadmap-review`)
        })
        .catch((e: unknown) => setError(errorMessage(e, 'ثبت پاسخ‌ها ناموفق بود.')))
        .finally(() => setSubmitting(false))
    },
    [question, questions, diagnosticId, answers, sessionId, index, nav],
  )

  const optionValues = useMemo(() => question?.options ?? [], [question])

  return (
    <Box className="ta-stagger">
      <BackHeader
        title="آزمون تعیین سطح"
        subtitle={questions ? diagnosticProgressLabel(Math.min(index + 1, total), total) : undefined}
        onBack={() => nav(-1)}
      />

      {loading && (
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '24px' }}>
          در حال ساخت آزمون…
        </Typography>
      )}

      {error && <ErrorState message={error} onRetry={() => void load()} />}

      {!loading && !error && question && (
        <Box sx={{ display: 'grid', gap: '18px' }}>
          <Box sx={{ p: '18px', borderRadius: '16px', border: `1px solid ${tokens.border}`, backgroundColor: tokens.surface }}>
            <MarkdownText sx={{ fontSize: 15, fontWeight: 700, lineHeight: 1.9 }}>{question.prompt}</MarkdownText>
          </Box>

          <Box sx={{ display: 'grid', gap: '8px' }}>
            {optionValues.map((opt, i) => (
              <Box
                key={i}
                component="button"
                type="button"
                disabled={submitting}
                onClick={() => answerAndAdvance(i)}
                sx={optionButtonSx}
              >
                <MarkdownText component="span" variant="inline" color="inherit" sx={{ fontSize: 'inherit' }}>{opt}</MarkdownText>
              </Box>
            ))}
            <Box
              component="button"
              type="button"
              disabled={submitting}
              onClick={() => answerAndAdvance(null)}
              sx={{ ...optionButtonSx, color: tokens.muted, borderStyle: 'dashed' }}
            >
              نمی‌دانم
            </Box>
          </Box>

          {submitting && (
            <Typography sx={{ textAlign: 'center', fontSize: 12, color: tokens.muted }}>
              در حال ثبت پاسخ‌ها…
            </Typography>
          )}
        </Box>
      )}

      {!loading && !error && !question && total === 0 && (
        <PrimaryButton onClick={() => void load()}>تلاش دوباره</PrimaryButton>
      )}
    </Box>
  )
}

const optionButtonSx = {
  textAlign: 'start' as const,
  p: '14px',
  border: `1px solid ${tokens.border}`,
  borderRadius: '14px',
  backgroundColor: tokens.surface,
  color: tokens.fg,
  fontFamily: 'inherit',
  fontSize: 13,
  cursor: 'pointer',
  '&:hover': { borderColor: tokens.teal },
  '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
}
