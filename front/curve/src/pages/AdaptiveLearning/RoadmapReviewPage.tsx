import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { ErrorState } from '../../shared/components/ErrorState'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { ApiError, errorMessage } from '../../shared/api/client'
import {
  activateRoadmap,
  generateRoadmap,
  getRoadmapPreview,
  getSession,
  pollGenerationJob,
  JobPollTimeoutError,
} from '../../shared/api/adaptiveLearningApi'
import { mapNodesToPreviewRows, totalMinutesLabel } from '../../shared/api/adaptiveLearningMappers'
import { clearGenerationKey, getOrCreateGenerationKey } from '../../utils/storage'
import { toFa } from '../../utils/faDigits'
import { GenerationStatus } from './components/GenerationStatus'
import type { GenerationJobResponse, RoadmapVersionResponse } from '../../shared/types/adaptiveLearning'
import { MarkdownText } from '../../shared/components/MarkdownText'

type Phase = 'loading' | 'generating' | 'ready' | 'error'

/** Enqueues (or resumes) roadmap generation, polls it to completion, and
 * shows the resulting preview with «شروع این مسیر» / «تغییر تنظیمات». If a
 * preview already exists (e.g. a reload after generation finished), it's
 * shown immediately without re-enqueuing. */
export function RoadmapReviewPage() {
  const { id: sessionId = '' } = useParams()
  const nav = useNavigate()
  useDocumentTitle('پیش‌نمایش نقشهٔ راه')

  const [phase, setPhase] = useState<Phase>('loading')
  const [job, setJob] = useState<GenerationJobResponse | null>(null)
  const [preview, setPreview] = useState<RoadmapVersionResponse | null>(null)
  const [expectedVersion, setExpectedVersion] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [activating, setActivating] = useState(false)
  const abortRef = useRef<AbortController | null>(null)

  const run = useCallback(async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setPhase('loading')
    setError(null)
    setJob(null)
    try {
      const session = await getSession(sessionId)
      setExpectedVersion(session.roadmap_version)

      try {
        const existing = await getRoadmapPreview(sessionId)
        setPreview(existing)
        setPhase('ready')
        return
      } catch (e: unknown) {
        if (!(e instanceof ApiError) || e.code !== 'ROADMAP_VERSION_NOT_FOUND') throw e
      }

      setPhase('generating')
      const key = getOrCreateGenerationKey(sessionId, 'roadmap')
      const enqueued = await generateRoadmap(sessionId, key)
      setJob(enqueued)
      const finalJob = await pollGenerationJob(enqueued.id, { onStatus: setJob, signal: controller.signal })
      if (finalJob.status === 'failed') return // GenerationStatus shows the retry action

      clearGenerationKey(sessionId, 'roadmap')
      const ready = await getRoadmapPreview(sessionId)
      setPreview(ready)
      setPhase('ready')
    } catch (e: unknown) {
      if (e instanceof DOMException && e.name === 'AbortError') return
      setPhase('error')
      setError(
        e instanceof JobPollTimeoutError
          ? 'ساخت محتوا بیش از حد انتظار طول کشید. احتمالاً سرویس تولید محتوا در دسترس نیست — دوباره تلاش کن.'
          : errorMessage(e, 'ساخت نقشهٔ راه ناموفق بود.'),
      )
    }
  }, [sessionId])

  useEffect(() => {
    void run()
    return () => abortRef.current?.abort()
  }, [run])

  const retry = useCallback(() => {
    clearGenerationKey(sessionId, 'roadmap')
    void run()
  }, [sessionId, run])

  const activate = useCallback(async () => {
    if (!preview) return
    setActivating(true)
    setError(null)
    try {
      await activateRoadmap(sessionId, { version_id: preview.id, expected_version: expectedVersion })
      nav(`/app/learn/${sessionId}`)
    } catch (e: unknown) {
      if (e instanceof ApiError && e.status === 409) {
        setError('این مسیر جای دیگری تغییر کرده؛ نسخهٔ تازه را بارگذاری می‌کنیم.')
        void run()
      } else {
        setError(errorMessage(e, 'فعال‌سازی مسیر ناموفق بود.'))
      }
    } finally {
      setActivating(false)
    }
  }, [preview, sessionId, expectedVersion, nav, run])

  const rows = preview ? mapNodesToPreviewRows(preview.nodes) : []

  return (
    <Box className="ta-stagger">
      <BackHeader title="پیش‌نمایش نقشهٔ راه" subtitle="مسیر پیشنهادی را بررسی کن" onBack={() => nav('/app/roadmap')} />

      {phase === 'loading' && (
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '24px' }}>
          در حال بررسی وضعیت جلسه…
        </Typography>
      )}

      {phase === 'error' && <ErrorState message={error ?? 'خطایی رخ داد.'} onRetry={retry} />}

      {phase === 'generating' && <GenerationStatus job={job} onRetry={retry} />}

      {phase === 'ready' && preview && (
        <Box sx={{ display: 'grid', gap: '14px' }}>
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>
            مجموع زمان این مسیر: {totalMinutesLabel(preview.total_minutes)}
          </Typography>

          <Box sx={{ display: 'grid', gap: '8px' }}>
            {rows.map((row) => (
              <Box
                key={row.id}
                sx={{
                  display: 'grid',
                  gridTemplateColumns: '28px 1fr auto',
                  alignItems: 'center',
                  gap: '10px',
                  p: '12px',
                  borderRadius: '14px',
                  border: `1px solid ${tokens.border}`,
                  backgroundColor: tokens.surface,
                }}
              >
                <Box
                  aria-hidden="true"
                  sx={{
                    width: 24,
                    height: 24,
                    borderRadius: '50%',
                    backgroundColor: tokens.aquaPale,
                    color: tokens.accent,
                    display: 'grid',
                    placeItems: 'center',
                    fontSize: 11,
                    fontWeight: 800,
                  }}
                >
                  {row.order}
                </Box>
                <Box>
                  <MarkdownText variant="compact" sx={{ fontSize: 13, fontWeight: 700 }}>{row.title}</MarkdownText>
                  <Typography sx={{ fontSize: 11, color: tokens.muted, mt: '2px' }}>
                    {row.typeLabel}، {row.minutesLabel}
                    {row.prerequisiteCount > 0 ? `، ${toFa(row.prerequisiteCount)} پیش‌نیاز` : ''}
                  </Typography>
                </Box>
              </Box>
            ))}
          </Box>

          {error && (
            <Typography role="alert" sx={{ fontSize: 12, color: tokens.error1, textAlign: 'center' }}>
              {error}
            </Typography>
          )}

          <Box sx={{ display: 'grid', gap: '8px' }}>
            <PrimaryButton disabled={activating} onClick={() => void activate()}>
              {activating ? 'در حال فعال‌سازی…' : 'شروع این مسیر'}
            </PrimaryButton>
            <SecondaryButton disabled={activating} onClick={() => nav('/app/learn/new')}>
              تغییر تنظیمات
            </SecondaryButton>
          </Box>
        </Box>
      )}
    </Box>
  )
}
