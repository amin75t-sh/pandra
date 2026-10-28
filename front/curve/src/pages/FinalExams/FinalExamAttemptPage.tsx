import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'
import { ApiError } from '../../shared/api/client'
import { getAttempt, type FinalExamAttempt } from '../../shared/api/finalExamApi'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { APP_INLINE_GUTTER } from '../../theme/layout'
import { tokens } from '../../theme/tokens'
import { ChapterAttemptView } from './components/ChapterAttemptView'
import { ExamPaperView } from './components/ExamPaperView'
import { ExamReviewView } from './components/ExamReviewView'

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.')

/** Full-bleed column for the exam screens: their own header and sticky footer. */
export function FullScreen({ children }: { children: React.ReactNode }) {
  return (
    <Box sx={{
      mx: `calc(-1 * ${APP_INLINE_GUTTER})`, mt: '-20px', minHeight: '100dvh', bgcolor: tokens.bg,
      display: 'flex', flexDirection: 'column',
    }}>
      {children}
    </Box>
  )
}

/** One route, three screens: sitting the exam, grading it afterwards, or a chapter drill. */
export function FinalExamAttemptPage() {
  const { id = '' } = useParams()
  const [attempt, setAttempt] = useState<FinalExamAttempt | null>(null)
  const [error, setError] = useState<string | null>(null)
  useDocumentTitle(attempt ? `${attempt.titleFa} — امتحان نهایی` : 'امتحان نهایی')

  useEffect(() => {
    let alive = true
    setAttempt(null); setError(null)
    getAttempt(id).then((a) => alive && setAttempt(a)).catch((e) => alive && setError(message(e)))
    return () => { alive = false }
  }, [id])

  if (error && !attempt) return <Typography role="alert" sx={{ p: '16px', color: tokens.error }}>{error}</Typography>
  if (!attempt) return <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 240 }}><CircularProgress /></Box>

  if (attempt.mode === 'chapter') return <ChapterAttemptView attempt={attempt} onChange={setAttempt} />
  return (
    <FullScreen>
      {attempt.finishedAt
        ? <ExamReviewView attempt={attempt} onChange={setAttempt} />
        : <ExamPaperView attempt={attempt} onChange={setAttempt} />}
    </FullScreen>
  )
}
