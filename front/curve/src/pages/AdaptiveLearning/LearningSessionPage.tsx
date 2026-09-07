import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { ErrorState } from '../../shared/components/ErrorState'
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
      resetAnswerState()
    } else {
      setPhase('done')
    }
  }, [lesson, stageIndex])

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
        resetAnswerState()
      }
    } catch (e: unknown) {
      setError(errorMessage(e, 'ثبت پاسخ ناموفق بود.'))
    } finally {
      setBusy(false)
    }
  }, [stage, dontKnow, selectedChoice, sessionId, continueFromServer])

  const isLastStage = !!lesson && stageIndex + 1 >= lesson.stages.length
  const primaryLabel = stage?.kind === 'question' ? 'ثبت پاسخ' : isLastStage ? 'پایان' : 'ادامه'
  const primaryDisabled = stage?.kind === 'question' && selectedChoice === null && !dontKnow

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
    if (stage?.kind === 'question') void submitAnswer()
    else void completeContentStage()
  }, [stage, submitAnswer, completeContentStage])

  const activeNodeId = currentNode(nodes)?.id

  return (
    <Box className="ta-stagger">
      <BackHeader title="یادگیری" onBack={() => nav('/app/roadmap')} />

      {nodes.length > 0 && (
        <Box sx={{ display: 'flex', gap: '6px', overflowX: 'auto', mb: '14px', pb: '2px' }}>
          {[...nodes]
            .sort((a, b) => a.order - b.order)
            .map((n) => (
              <Box key={n.id} sx={{ flex: 'none', minWidth: 150 }}>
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

      {phase === 'loading' && (
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '24px' }}>
          در حال بررسی وضعیت درس…
        </Typography>
      )}

      {phase === 'error' && <ErrorState message={error ?? 'خطایی رخ داد.'} onRetry={retry} />}

      {phase === 'generating' && <GenerationStatus job={job} onRetry={retry} />}

      {phase === 'ready' && stage && (
        <LessonStageCard
          stage={stage}
          sources={sources}
          selectedChoice={selectedChoice}
          dontKnowSelected={dontKnow}
          onSelectChoice={setSelectedChoice}
          onToggleDontKnow={() => setDontKnow((d) => !d)}
          onPrimary={onPrimary}
          primaryLabel={primaryLabel}
          primaryDisabled={primaryDisabled}
          busy={busy}
          helpMessage={helpMessage}
          onRequestHint={() => setHelpMessage(HINT_MESSAGE)}
          onRequestSimpler={() => setHelpMessage(SIMPLER_MESSAGE)}
          wrongBanner={wrongBanner}
        />
      )}

      {phase === 'done' && (
        <Box sx={{ display: 'grid', gap: '12px', textAlign: 'center', mt: '24px' }}>
          <Typography sx={{ fontSize: 15, fontWeight: 800 }}>این گام را تمام کردی 🎉</Typography>
          <PrimaryButton onClick={() => nav(`/app/learn/${sessionId}/adaptation`)}>
            بررسی تغییرات پیشنهادی مسیر
          </PrimaryButton>
          <SecondaryButton onClick={() => nav('/app/roadmap')}>بازگشت به نقشه‌های راه</SecondaryButton>
        </Box>
      )}

      {error && phase !== 'error' && (
        <Typography role="alert" sx={{ fontSize: 12, color: tokens.error1, textAlign: 'center', mt: '10px' }}>
          {error}
        </Typography>
      )}
    </Box>
  )
}
