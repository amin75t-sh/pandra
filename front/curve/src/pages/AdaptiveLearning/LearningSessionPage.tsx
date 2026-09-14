import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens, iconSize } from '../../theme/tokens'
import {
  APP_INLINE_GUTTER,
  BOTTOM_NAV_HEIGHT,
  BOTTOM_SAFE_AREA,
  FIXED_APP_SURFACE_WIDTH,
} from '../../theme/layout'
import { BackHeader } from '../../shared/components/AppHeader'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { Card } from '../../shared/components/Card'
import { ErrorState } from '../../shared/components/ErrorState'
import { GeneratingLoader } from '../../shared/components/GeneratingLoader'
import { ProgressTrack } from '../../shared/components/ProgressTrack'
import { AppIcon } from '../../shared/icons/AppIcon'
import { toFa } from '../../utils/faDigits'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { ApiError, errorMessage } from '../../shared/api/client'
import {
  JobPollTimeoutError,
  completeStage,
  generateNodeLesson,
  getActiveRoadmap,
  getCurrentLesson,
  pollGenerationJob,
  submitStageAttempt,
} from '../../shared/api/adaptiveLearningApi'
import {
  currentNode,
  jobStatusMessage,
  nodeStatusToBookmarkState,
  sourcesForStage,
} from '../../shared/api/adaptiveLearningMappers'
import { clearGenerationKey, getOrCreateGenerationKey } from '../../utils/storage'
import { GenerationStatus } from './components/GenerationStatus'
import { LearningBookmark } from './components/LearningBookmark'
import { LessonStageCard } from './components/LessonStageCard'
import type {
  GenerationJobResponse,
  LessonVersionResponse,
  RoadmapNodeOut,
} from '../../shared/types/adaptiveLearning'

type Phase = 'loading' | 'generating' | 'ready' | 'done' | 'error'

const HINT_MESSAGE = 'برای این سؤال، دوباره متن آموزشی بالا را مرور کن.'
const SIMPLER_MESSAGE = 'توضیح ساده‌تر: با دقت به تعریف اصلی نگاه کن و هر گزینه را با آن مقایسه کن.'

/**
 * Steps through the current node's lesson one stage at a time. Generates the
 * lesson on first visit if it doesn't exist yet.
 *
 * Stage and node transitions are server-authoritative: the client advances
 * only from the transition returned by the complete/attempt endpoints.
 */
export function LearningSessionPage() {
  const { id: sessionId = '' } = useParams()
  const nav = useNavigate()
  useDocumentTitle('یادگیری')

  const [phase, setPhase] = useState<Phase>('loading')
  const [nodes, setNodes] = useState<RoadmapNodeOut[]>([])
  const [lesson, setLesson] = useState<LessonVersionResponse | null>(null)
  const [job, setJob] = useState<GenerationJobResponse | null>(null)
  const [stageIndex, setStageIndex] = useState(0)
  /** The furthest stage reached in this lesson. Anything before it has already
   * been completed on the server, so revisiting it via «برگشت» is read-only. */
  const [furthestIndex, setFurthestIndex] = useState(0)
  const [selectedChoice, setSelectedChoice] = useState<number | null>(null)
  const [dontKnow, setDontKnow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [wrongBanner, setWrongBanner] = useState(false)
  const [helpMessage, setHelpMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  const load = useCallback(async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setPhase('loading')
    setError(null)
    setJob(null)
    try {
      const roadmap = await getActiveRoadmap(sessionId)
      setNodes(roadmap.nodes)
      const node = currentNode(roadmap.nodes)
      if (!node) {
        setPhase('error')
        setError('این مسیر هنوز گامی ندارد.')
        return
      }

      try {
        const existing = await getCurrentLesson(sessionId)
        setLesson(existing)
        const pendingIndex = existing.stages.findIndex((item) => item.status !== 'completed')
        setStageIndex(pendingIndex >= 0 ? pendingIndex : 0)
        setFurthestIndex(pendingIndex >= 0 ? pendingIndex : 0)
        setPhase('ready')
        return
      } catch (e: unknown) {
        if (!(e instanceof ApiError) || e.code !== 'LESSON_NOT_FOUND') throw e
      }

      setPhase('generating')
      const genKind = `lesson.${node.id}`
      const key = getOrCreateGenerationKey(sessionId, genKind)
      const enqueued = await generateNodeLesson(sessionId, node.id, key)
      setJob(enqueued)
      const finalJob = await pollGenerationJob(enqueued.id, { onStatus: setJob, signal: controller.signal })
      if (finalJob.status === 'failed') return

      clearGenerationKey(sessionId, genKind)
      const ready = await getCurrentLesson(sessionId)
      setLesson(ready)
      const pendingIndex = ready.stages.findIndex((item) => item.status !== 'completed')
      setStageIndex(pendingIndex >= 0 ? pendingIndex : 0)
      setFurthestIndex(pendingIndex >= 0 ? pendingIndex : 0)
      setPhase('ready')
    } catch (e: unknown) {
      if (e instanceof DOMException && e.name === 'AbortError') return
      setPhase('error')
      setError(
        e instanceof JobPollTimeoutError
          ? 'ساخت محتوا بیش از حد انتظار طول کشید. احتمالاً سرویس تولید محتوا در دسترس نیست — دوباره تلاش کن.'
          : errorMessage(e, 'بارگذاری درس ناموفق بود.'),
      )
    }
  }, [sessionId])

  useEffect(() => {
    void load()
    return () => abortRef.current?.abort()
  }, [load])

  const retry = useCallback(() => {
    const node = currentNode(nodes)
    if (node) clearGenerationKey(sessionId, `lesson.${node.id}`)
    void load()
  }, [sessionId, nodes, load])

  const resetAnswerState = () => {
    setSelectedChoice(null)
    setDontKnow(false)
    setWrongBanner(false)
    setHelpMessage(null)
  }

  const advance = useCallback(() => {
    if (!lesson) return
    if (stageIndex + 1 < lesson.stages.length) {
      setStageIndex(stageIndex + 1)
      setFurthestIndex((f) => Math.max(f, stageIndex + 1))
      resetAnswerState()
    } else {
      setPhase('done')
    }
  }, [lesson, stageIndex])

  const goBack = useCallback(() => {
    if (stageIndex === 0) return
    setStageIndex(stageIndex - 1)
    setError(null)
    resetAnswerState()
  }, [stageIndex])

  // Each stage starts at the top — otherwise a long stage leaves the next one
  // scrolled halfway down.
  useEffect(() => {
    window.scrollTo({ top: 0 })
  }, [stageIndex])

  const continueFromServer = useCallback(async (transition: {
    node_status: string
    next_node_id: string | null
    session_status: string
  }) => {
    if (transition.session_status === 'adaptation_review') {
      setPhase('done')
      return
    }
    if (transition.node_status === 'completed' && transition.next_node_id) {
      setLesson(null)
      setStageIndex(0)
      setFurthestIndex(0)
      await load()
      return
    }
    advance()
  }, [advance, load])

  const stage = lesson?.stages[stageIndex] ?? null
  const sources = useMemo(
    () => (stage && lesson ? sourcesForStage(stage, lesson.source_pack) : []),
    [stage, lesson],
  )

  const submitAnswer = useCallback(async () => {
    if (!stage) return
    setBusy(true)
    setError(null)
    try {
      const answer = dontKnow ? {} : { choice: selectedChoice as number }
      const result = await submitStageAttempt(sessionId, stage.id, { answer })
      if (result.next_action === 'continue') {
        await continueFromServer(result)
      } else if (result.next_action === 'hint') {
        setWrongBanner(true)
        setHelpMessage(HINT_MESSAGE)
        setSelectedChoice(null)
        setDontKnow(false)
      } else if (result.next_action === 'simpler_explanation') {
        setWrongBanner(true)
        setHelpMessage(SIMPLER_MESSAGE)
        setSelectedChoice(null)
        setDontKnow(false)
      } else if (result.next_action === 'remedial_stage') {
        const refreshed = await getCurrentLesson(sessionId)
        setLesson(refreshed)
        setStageIndex(refreshed.stages.length - 1)
        setFurthestIndex(refreshed.stages.length - 1)
        resetAnswerState()
      }
    } catch (e: unknown) {
      setError(errorMessage(e, 'ثبت پاسخ ناموفق بود.'))
    } finally {
      setBusy(false)
    }
  }, [stage, dontKnow, selectedChoice, sessionId, continueFromServer])

  const reviewing = stageIndex < furthestIndex
  const isLastStage = !!lesson && stageIndex + 1 >= lesson.stages.length
  const primaryLabel = reviewing ? 'ادامه' : stage?.kind === 'question' ? 'ثبت پاسخ' : isLastStage ? 'پایان' : 'ادامه'
  const primaryDisabled = !reviewing && stage?.kind === 'question' && selectedChoice === null && !dontKnow

  const completeContentStage = useCallback(async () => {
    if (!stage) return
    setBusy(true)
    setError(null)
    try {
      const transition = await completeStage(sessionId, stage.id)
      await continueFromServer(transition)
    } catch (e: unknown) {
      setError(errorMessage(e, 'ثبت پیشرفت ناموفق بود.'))
    } finally {
      setBusy(false)
    }
  }, [stage, sessionId, continueFromServer])

  const onPrimary = useCallback(() => {
    // A revisited stage is already completed server-side; re-submitting would
    // log a second attempt against mastery, so just step forward locally.
    if (reviewing) advance()
    else if (stage?.kind === 'question') void submitAnswer()
    else void completeContentStage()
  }, [reviewing, advance, stage, submitAnswer, completeContentStage])

  const sortedNodes = useMemo(() => [...nodes].sort((a, b) => a.order - b.order), [nodes])
  const activeNodeId = currentNode(nodes)?.id
  const activeNodeIndex = sortedNodes.findIndex((n) => n.id === activeNodeId)

  // Keep the current step in view — on a phone the strip is wider than the
  // screen, and the active step is usually past the first one.
  const activeBookmarkRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    activeBookmarkRef.current?.scrollIntoView({ block: 'nearest', inline: 'center' })
  }, [activeNodeId])

  const stageCount = lesson?.stages.length ?? 0
  const stageProgress = stageCount > 0 ? ((stageIndex + 1) / stageCount) * 100 : 0
  const showActionBar = phase === 'ready' && !!stage

  return (
    <>
      <Box className="ta-stagger">
        <BackHeader
          title="یادگیری"
          subtitle={sortedNodes.length > 0 && activeNodeIndex >= 0
            ? `گام ${toFa(activeNodeIndex + 1)} از ${toFa(sortedNodes.length)}`
            : undefined}
          onBack={() => nav('/app/roadmap')}
        />

        {sortedNodes.length > 0 && (
          <Box
            component="nav"
            aria-label="گام‌های مسیر"
            sx={{
              display: 'flex',
              gap: '8px',
              overflowX: 'auto',
              scrollSnapType: 'x mandatory',
              scrollbarWidth: 'none',
              '&::-webkit-scrollbar': { display: 'none' },
              // Bleed to the column edges so a step scrolls off-screen instead
              // of being sliced by the shell's gutter.
              mx: `calc(-1 * ${APP_INLINE_GUTTER})`,
              px: APP_INLINE_GUTTER,
              scrollPaddingInline: APP_INLINE_GUTTER,
              mb: '16px',
            }}
          >
            {sortedNodes.map((n) => (
              <Box
                key={n.id}
                ref={n.id === activeNodeId ? activeBookmarkRef : undefined}
                sx={{ flex: 'none', width: 176, scrollSnapAlign: 'start' }}
              >
                <LearningBookmark
                  compact
                  state={n.id === activeNodeId ? 'active' : nodeStatusToBookmarkState(n.status)}
                  label={n.learning_objective}
                  remedial={n.node_key.startsWith('remediation-')}
                />
              </Box>
            ))}
          </Box>
        )}

        {phase === 'ready' && stage && stageCount > 0 && (
          <Box sx={{ display: 'grid', gap: '8px', mb: '16px' }}>
            <Typography sx={{ fontSize: 13, fontWeight: 700, color: tokens.fg }}>
              مرحلهٔ {toFa(stageIndex + 1)} از {toFa(stageCount)}
            </Typography>
            <ProgressTrack value={stageProgress} color={tokens.accent} />
          </Box>
        )}

        {phase === 'loading' && (
          <GeneratingLoader title="در حال آماده‌سازی درس" subtitle="وضعیت این گام را بررسی می‌کنم؛ چند لحظه صبر کن." />
        )}

        {phase === 'error' && <ErrorState message={error ?? 'خطایی رخ داد.'} onRetry={retry} />}

        {phase === 'generating' && (job?.status === 'failed'
          ? <GenerationStatus job={job} onRetry={retry} />
          : (
            <GeneratingLoader
              title={job ? jobStatusMessage(job) : 'در حال آماده‌سازی…'}
              subtitle="محتوای این گام را از متن کتاب درسی می‌سازم."
            />
          ))}

        {phase === 'ready' && stage && (
          <LessonStageCard
            stage={stage}
            sources={sources}
            selectedChoice={selectedChoice}
            dontKnowSelected={dontKnow}
            onSelectChoice={setSelectedChoice}
            onToggleDontKnow={() => setDontKnow((d) => !d)}
            busy={busy}
            answered={reviewing}
            helpMessage={helpMessage}
            onRequestHint={() => setHelpMessage(HINT_MESSAGE)}
            onRequestSimpler={() => setHelpMessage(SIMPLER_MESSAGE)}
            wrongBanner={wrongBanner}
          />
        )}

        {phase === 'done' && (
          <Card p="24px" sx={{ display: 'grid', justifyItems: 'center', gap: '16px', textAlign: 'center' }}>
            <Box
              aria-hidden="true"
              sx={{ width: 56, height: 56, borderRadius: '50%', display: 'grid', placeItems: 'center', backgroundColor: tokens.accentSoft, color: tokens.accent }}
            >
              <AppIcon name="medal" sx={{ '& svg': { width: iconSize.lg, height: iconSize.lg } }} />
            </Box>
            <Box sx={{ display: 'grid', gap: '4px' }}>
              <Typography component="h2" sx={{ fontSize: 16, fontWeight: 800 }}>این گام را تمام کردی</Typography>
              <Typography sx={{ fontSize: 13, color: tokens.muted }}>
                بر اساس پاسخ‌هایت، مسیر یادگیری‌ات را می‌شود بهتر کرد.
              </Typography>
            </Box>
            <Box sx={{ display: 'grid', gap: '12px', width: '100%' }}>
              <PrimaryButton onClick={() => nav(`/app/learn/${sessionId}/adaptation`)}>
                بررسی تغییرات پیشنهادی مسیر
              </PrimaryButton>
              <SecondaryButton onClick={() => nav('/app/roadmap')}>بازگشت به نقشه‌های راه</SecondaryButton>
            </Box>
          </Card>
        )}

        {error && phase !== 'error' && !showActionBar && (
          <Typography role="alert" sx={{ fontSize: 13, color: tokens.error, textAlign: 'center', mt: '12px' }}>
            {error}
          </Typography>
        )}
      </Box>

      {/* Outside `.ta-stagger` on purpose: its entrance animation leaves a
          transform on each child, and a transformed ancestor becomes the
          containing block for `position: fixed` — the bar would then scroll
          with the card instead of staying above the bottom nav. */}
      {showActionBar && (
        <Box
          sx={{
            position: 'fixed',
            insetInlineStart: 0,
            insetInlineEnd: 0,
            bottom: `calc(${BOTTOM_NAV_HEIGHT}px + ${BOTTOM_SAFE_AREA})`,
            width: FIXED_APP_SURFACE_WIDTH,
            marginInline: 'auto',
            px: APP_INLINE_GUTTER,
            pt: '24px',
            pb: '16px',
            display: 'grid',
            gap: '8px',
            zIndex: 15,
            // Fades content out as it scrolls under the bar.
            background: `linear-gradient(to bottom, transparent, ${tokens.bg} 24px)`,
          }}
        >
          {error && (
            <Typography role="alert" sx={{ fontSize: 13, color: tokens.error, textAlign: 'center' }}>
              {error}
            </Typography>
          )}
          {/* DOM order = RTL visual order: back on the start (right) edge,
              forward on the end, matching the chevrons' directions. */}
          <Box sx={{ display: 'grid', gridTemplateColumns: '1fr 2fr', gap: '8px' }}>
            <SecondaryButton
              disabled={stageIndex === 0 || busy}
              onClick={goBack}
              startIcon={<AppIcon name="back" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />}
            >
              برگشت
            </SecondaryButton>
            <PrimaryButton
              disabled={primaryDisabled || busy}
              onClick={onPrimary}
              endIcon={<AppIcon name="chevron" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />}
            >
              {busy ? 'در حال ثبت…' : primaryLabel}
            </PrimaryButton>
          </Box>
        </Box>
      )}
    </>
  )
}
