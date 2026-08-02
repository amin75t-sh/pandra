import { apiFetch } from './client'
import { getToken } from '../../utils/storage'
import type {
  ActivateRoadmapRequest,
  AdaptationProposalResponse,
  ApplyProposalRequest,
  AttemptResultResponse,
  CatalogResponse,
  CreateSessionInput,
  DiagnosticResponse,
  DiagnosticResultResponse,
  DiagnosticSkipRequest,
  DiagnosticSubmitRequest,
  GenerationJobResponse,
  LessonVersionResponse,
  RoadmapVersionResponse,
  SessionResponse,
  StageTransitionResponse,
  SubmitAttemptRequest,
} from '../types/adaptiveLearning'

/**
 * Typed client for the AdaptiveLearning module (`/api/adaptive-sessions`,
 * `/api/generation-jobs`, `/api/catalog`).
 *
 * Roadmap and lesson generation are asynchronous: the POST enqueues a durable
 * job and returns `202 + GenerationJobResponse` — callers must poll
 * `getGenerationJob` (see `pollGenerationJob`) until it reaches a terminal
 * status before reading the generated preview/lesson.
 */

const authHeader = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken() ?? ''}`,
})

const withIdempotencyKey = (key: string): Record<string, string> => ({
  ...authHeader(),
  'Idempotency-Key': key,
})

// ---- catalog ------------------------------------------------------------------
export const getCatalog = () => apiFetch<CatalogResponse>('/api/catalog/books', { headers: authHeader() })

// ---- session ------------------------------------------------------------------
export const createSession = (body: CreateSessionInput) =>
  apiFetch<SessionResponse>('/api/adaptive-sessions', {
    method: 'POST',
    body: JSON.stringify(body),
    headers: authHeader(),
  })

export const getSession = (sessionId: string) =>
  apiFetch<SessionResponse>(`/api/adaptive-sessions/${sessionId}`, { headers: authHeader() })

// ---- diagnostic ---------------------------------------------------------------
const diagnosticStarts = new Map<string, Promise<DiagnosticResponse>>()

export const startDiagnostic = (sessionId: string): Promise<DiagnosticResponse> => {
  const pending = diagnosticStarts.get(sessionId)
  if (pending) return pending

  const request = apiFetch<DiagnosticResponse>(`/api/adaptive-sessions/${sessionId}/diagnostic/start`, {
    method: 'POST',
    headers: authHeader(),
  })
  diagnosticStarts.set(sessionId, request)
  const clear = () => {
    if (diagnosticStarts.get(sessionId) === request) diagnosticStarts.delete(sessionId)
  }
  void request.then(clear, clear)
  return request
}

export const submitDiagnostic = (sessionId: string, body: DiagnosticSubmitRequest) =>
  apiFetch<DiagnosticResultResponse>(`/api/adaptive-sessions/${sessionId}/diagnostic/submit`, {
    method: 'POST',
    body: JSON.stringify(body),
    headers: authHeader(),
  })

export const skipDiagnostic = (sessionId: string, body: DiagnosticSkipRequest) =>
  apiFetch<SessionResponse>(`/api/adaptive-sessions/${sessionId}/diagnostic/skip`, {
    method: 'POST',
    body: JSON.stringify(body),
    headers: authHeader(),
  })

// ---- roadmap (generation is async: 202 + job) ----------------------------------
export const generateRoadmap = (sessionId: string, idempotencyKey: string) =>
  apiFetch<GenerationJobResponse>(`/api/adaptive-sessions/${sessionId}/roadmap/generate`, {
    method: 'POST',
    headers: withIdempotencyKey(idempotencyKey),
  })

export const getRoadmapPreview = (sessionId: string) =>
  apiFetch<RoadmapVersionResponse>(`/api/adaptive-sessions/${sessionId}/roadmap/preview`, {
    headers: authHeader(),
  })

export const getActiveRoadmap = (sessionId: string) =>
  apiFetch<RoadmapVersionResponse>(`/api/adaptive-sessions/${sessionId}/roadmap/active`, {
    headers: authHeader(),
  })

export const activateRoadmap = (sessionId: string, body: ActivateRoadmapRequest) =>
  apiFetch<RoadmapVersionResponse>(`/api/adaptive-sessions/${sessionId}/roadmap/activate`, {
    method: 'POST',
    body: JSON.stringify(body),
    headers: authHeader(),
  })

// ---- staged lessons -------------------------------------------------------------
export const generateNodeLesson = (sessionId: string, nodeId: string, idempotencyKey: string) =>
  apiFetch<GenerationJobResponse>(`/api/adaptive-sessions/${sessionId}/nodes/${nodeId}/lesson`, {
    method: 'POST',
    headers: withIdempotencyKey(idempotencyKey),
  })

export const getCurrentLesson = (sessionId: string) =>
  apiFetch<LessonVersionResponse>(`/api/adaptive-sessions/${sessionId}/lesson/current`, {
    headers: authHeader(),
  })

export const submitStageAttempt = (sessionId: string, stageId: string, body: SubmitAttemptRequest) =>
  apiFetch<AttemptResultResponse>(`/api/adaptive-sessions/${sessionId}/stages/${stageId}/attempts`, {
    method: 'POST',
    body: JSON.stringify(body),
    headers: authHeader(),
  })

export const completeStage = (sessionId: string, stageId: string) =>
  apiFetch<StageTransitionResponse>(
    `/api/adaptive-sessions/${sessionId}/stages/${stageId}/complete`,
    { method: 'POST', headers: authHeader() },
  )

// ---- adaptation proposals ---------------------------------------------------------
export const generateAdaptationProposal = (sessionId: string) =>
  apiFetch<AdaptationProposalResponse>(
    `/api/adaptive-sessions/${sessionId}/adaptation-proposals/generate`,
    { method: 'POST', headers: authHeader() },
  )

export const getCurrentAdaptationProposal = (sessionId: string) =>
  apiFetch<AdaptationProposalResponse>(
    `/api/adaptive-sessions/${sessionId}/adaptation-proposals/current`,
    { headers: authHeader() },
  )

export const applyAdaptationProposal = (sessionId: string, proposalId: string, body: ApplyProposalRequest) =>
  apiFetch<RoadmapVersionResponse>(
    `/api/adaptive-sessions/${sessionId}/adaptation-proposals/${proposalId}/apply`,
    { method: 'POST', body: JSON.stringify(body), headers: authHeader() },
  )

// ---- generation jobs --------------------------------------------------------------
export const getGenerationJob = (jobId: string) =>
  apiFetch<GenerationJobResponse>(`/api/generation-jobs/${jobId}`, { headers: authHeader() })

const TERMINAL_JOB_STATUSES = new Set<GenerationJobResponse['status']>(['succeeded', 'failed'])

export interface PollOptions {
  intervalMs?: number
  /** Called on every status change (including the first read). */
  onStatus?: (job: GenerationJobResponse) => void
  signal?: AbortSignal
}

/** Polls `getGenerationJob` until it reaches a terminal status. The backend
 * also exposes an SSE stream (`/api/generation-jobs/{id}/events`); polling is
 * used here instead since it needs no special client plumbing and the job
 * status endpoint already exists for it. */
export async function pollGenerationJob(
  jobId: string,
  { intervalMs = 1500, onStatus, signal }: PollOptions = {},
): Promise<GenerationJobResponse> {
  let last: GenerationJobResponse['status'] | null = null
  for (;;) {
    if (signal?.aborted) throw new DOMException('polling aborted', 'AbortError')
    const job = await getGenerationJob(jobId)
    if (job.status !== last) {
      onStatus?.(job)
      last = job.status
    }
    if (TERMINAL_JOB_STATUSES.has(job.status)) return job
    await new Promise((resolve) => setTimeout(resolve, intervalMs))
  }
}
