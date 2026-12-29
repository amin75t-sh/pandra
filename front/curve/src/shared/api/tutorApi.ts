import { apiFetch, ApiError, BASE, UNAUTHORIZED_EVENT, dispatchPaymentRequired, type ErrorEnvelope } from './client'
import { getToken } from '../../utils/storage'
import { downscaleImage } from '../../utils/downscaleImage'

/** A subject offered for chat scope, with an availability flag (true when the
 * backend corpus has at least one book of that subject). */
export interface SubjectInfo {
  subject: string // Persian label, e.g. "شیمی"
  subject_en: string // english id, e.g. "chemistry"
  available: boolean
  /** In the learner's own grade and رشته; null/absent when the profile has no
   * grade (the new-chat picker then shows every subject). */
  for_learner?: boolean | null
}

/** One conversation. The subject can change at an explicit revision boundary. The
 * summary fields exist for the history list and are derived server-side. */
export interface ChatSession {
  subject_revision?: number
  id: string
  subject: string
  subject_en: string | null
  title: string | null
  created_at: string | null
  updated_at: string | null
  message_count: number
  last_message_preview: string
}

/** A learn-a-topic suggestion the backend attaches to an AI answer when the
 * question is broad enough to warrant a full roadmap. */
export type RoadmapSuggestionStatus =
  | 'pending' | 'accepted' | 'declined' | 'created' | 'failed'

export interface RoadmapSuggestion {
  title: string
  subject: string
  closing_line?: string
  reason_code?: string
  reason?: string
  status?: RoadmapSuggestionStatus
  roadmap_id?: string | null
}

export interface AnswerMeta {
  question_type: string
  depth: string
  grounding_status: string
}

export interface EvidenceSource {
  chunk_id?: string | null
  subject?: string | null
  book?: string | null
  /** "official_textbook" | "supplementary" — the latter is shown as کمک‌درسی. */
  source_kind?: string | null
  grade?: string | null
  chapter?: string | null
  section_title?: string | null
  page_start?: number | null
  page_end?: number | null
  content: string
  relevance_score?: number | null
}

export interface Evidence {
  sources: EvidenceSource[]
}

export interface NextAction {
  type: string
  label: string
  prompt: string
}

/** A multiple-choice question the tutor asked the student.
 *
 * `correct_index` and `explanation` arrive with the question so the answer can be
 * shown instantly once the backend grades it — grading is an integer comparison,
 * not a generation, which is why the quick-check loop costs no model call. */
export interface QuizQuestion {
  question: string
  options: string[]
  correct_index: number
  explanation?: string
  difficulty?: string
  source_chunk_ids?: string[]
  /** asked → the options are live; answered → the result is shown. */
  status: 'asked' | 'answered' | 'skipped'
  selected_index?: number | null
}

/** What the vision boundary read out of an attached image, plus where the
 * student left it. `pending` means the card is still waiting on them. */
export interface ImageReading {
  kind: 'chart' | 'problem' | 'textbook_page' | 'other' | 'unreadable'
  reading: string
  subject: string
  data: Record<string, unknown>
  verbatim: string[]
  query: string
  unclear: string[]
  status: 'pending' | 'confirmed' | 'corrected' | 'skipped'
}

export interface TutorUpload {
  attachment_id: string
  url: string
  width: number
  height: number
}

export interface TutorVoiceUpload {
  voice_id: string
  url: string
  duration_ms: number
  waveform: number[]
}

export interface TeachingCard {
  id: string
  number: string
  title: string
  status: 'solved' | 'insufficient' | 'unclear'
  steps: { id: string; body: string; source_indices: number[] }[]
  final: string | null
  guidance?: string
  suggestions: NextAction[]
}

export interface ChatMessage {
  subject_at_send?: string
  subject_revision?: number
  teaching?: { version: 1; reading?: string; cards: TeachingCard[] }
  author: 'ai' | 'user'
  text: string
  id?: string | null
  session_id?: string | null
  answer_meta?: AnswerMeta | null
  evidence?: Evidence
  next_actions?: NextAction[]
  suggested_roadmap?: RoadmapSuggestion | null
  quiz?: QuizQuestion | null
  attachment_url?: string | null
  image_reading?: ImageReading | null
  voice_url?: string | null
  voice_duration_ms?: number | null
  voice_waveform?: number[] | null
}

/** Subjects the selector renders. */
export const fetchSubjects = () =>
  apiFetch<{ subjects: SubjectInfo[] }>('/api/app/tutor/subjects', {
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })

/** The user's conversations, newest-used first. `subject` narrows to one
 * subject; `q` searches titles and message text. */
export const listSessions = (params: { subject?: string; q?: string } = {}) => {
  const qs = new URLSearchParams()
  if (params.subject) qs.set('subject', params.subject)
  if (params.q?.trim()) qs.set('q', params.q.trim())
  const suffix = qs.toString() ? `?${qs}` : ''
  return apiFetch<{ sessions: ChatSession[] }>(
    `/api/app/tutor/sessions${suffix}`,
    { headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )
}

/** Open a conversation for a subject: the backend reuses the newest EMPTY chat
 * of that subject, so tapping «گفتگوی جدید» twice doesn't leave a blank row. */
export const createSession = (subject: string) =>
  apiFetch<ChatSession>('/api/app/tutor/sessions', {
    method: 'POST',
    body: JSON.stringify({ subject }),
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })

/** Delete a conversation and its messages. A roadmap built from it survives. */
export const deleteSession = (sessionId: string) =>
  apiFetch<void>(`/api/app/tutor/sessions/${sessionId}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })

/** Messages for one conversation (seeds a subject-scoped opener when empty). */
export const fetchSessionMessages = (sessionId: string) =>
  apiFetch<{ messages: ChatMessage[] }>(
    `/api/app/tutor/sessions/${sessionId}/messages`,
    { headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )

/** Send a message; the reply is scoped to the session's subject.
 * `attachmentId` routes it through the image path — the caller uploads first
 * via `uploadTutorImage()`, then sends the text (possibly empty) alongside
 * the returned attachment id. */
export const sendMessage = (
  sessionId: string,
  text: string,
  attachmentId?: string,
  voiceId?: string,
) =>
  apiFetch<{ user: ChatMessage; ai: ChatMessage }>(
    `/api/app/tutor/sessions/${sessionId}/messages`,
    {
      method: 'POST',
      body: JSON.stringify({
        text,
        attachment_id: attachmentId,
        ...(voiceId ? { voice_id: voiceId } : null),
      }),
      headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    },
  )

/** Signed paths belong to the API host, which can differ from the PWA host. */
export function tutorMediaUrl(url: string): string {
  return url.startsWith('/api/') ? `${BASE}${url}` : url
}

/** Upload one image. The caller downscales first — see downscaleImage(). */
export async function uploadTutorImage(file: File, signal?: AbortSignal): Promise<TutorUpload> {
  const blob = await downscaleImage(file)
  signal?.throwIfAborted()
  const body = new FormData()
  body.append('file', blob, 'image.jpg')
  const res = await fetch(`${BASE}/api/app/tutor/uploads`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    signal,
    body, // no Content-Type: the browser sets the multipart boundary
  })
  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    // Two error shapes reach this route: the APIError envelope
    // {"error": {...}} (the 402 billing gate, 401 auth, 429/5xx) and the raw
    // FastAPI HTTPException from UploadRejected, {"detail": {"code","message"}}.
    // Read both so a 402 shows its real plan/quota/bamboo message and opens the
    // paywall sheet instead of collapsing into the generic upload-failed toast.
    const errBody = (await res.json().catch(() => null)) as
      | { error?: ErrorEnvelope; detail?: ErrorEnvelope }
      | null
    const err = errBody?.error ?? errBody?.detail ?? {}
    if (res.status === 402) dispatchPaymentRequired(err)
    throw new ApiError(
      res.status,
      err.code ?? 'UPLOAD_REJECTED',
      err.message ?? 'آپلود عکس ناموفق بود.',
    )
  }
  return (await res.json()) as TutorUpload
}

/** Upload one compressed voice clip and receive its signed playback URL. */
export async function uploadTutorVoice(
  blob: Blob,
  durationMs: number,
  waveform: number[],
  signal?: AbortSignal,
): Promise<TutorVoiceUpload> {
  const ext = blob.type.includes('mp4')
    ? 'm4a'
    : blob.type.includes('ogg')
      ? 'ogg'
      : blob.type.includes('wav')
        ? 'wav'
        : 'webm'
  const body = new FormData()
  body.append('file', blob, `voice.${ext}`)
  body.append('duration_ms', String(Math.max(0, Math.round(durationMs))))
  body.append('waveform', JSON.stringify(waveform))
  const res = await fetch(`${BASE}/api/app/tutor/voices`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    body, signal,
  })
  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    const errBody = (await res.json().catch(() => null)) as
      | { error?: ErrorEnvelope; detail?: ErrorEnvelope }
      | null
    const err = errBody?.error ?? errBody?.detail ?? {}
    if (res.status === 402) dispatchPaymentRequired(err)
    throw new ApiError(
      res.status,
      err.code ?? 'UPLOAD_REJECTED',
      err.message ?? 'آپلود فایل صوتی ناموفق بود.',
    )
  }
  return (await res.json()) as TutorVoiceUpload
}

/** Confirm a pending reading and receive the grounded answer. */
export const confirmReading = (sessionId: string, messageId: string) =>
  apiFetch<{ user: ChatMessage; ai: ChatMessage }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/confirm-reading`,
    { method: 'POST', headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )

/** Drop a pending reading without answering from it. */
export const skipReading = (sessionId: string, messageId: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/skip-reading`,
    { method: 'POST', headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )

/** POST accept-roadmap — kick off the background roadmap build. */
export const acceptRoadmapSuggestion = (sessionId: string, messageId: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/accept-roadmap`,
    { method: 'POST', headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )

/** POST decline-roadmap — terminal dismiss. */
export const declineRoadmapSuggestion = (sessionId: string, messageId: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/decline-roadmap`,
    { method: 'POST', headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )

/** Parse one SSE block ("event: X\ndata: {json}"). Pure — unit-checkable. */
export function parseSseBlock(block: string): { event: string; data: unknown } | null {
  let event = 'message'
  let data = ''
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data += line.slice(5).trim()
  }
  if (!data) return null
  try {
    return { event, data: JSON.parse(data) }
  } catch {
    return null
  }
}

export interface StreamHandlers {
  onStatus?: (phase: string) => void
  onToken: (delta: string) => void
  onDone: (payload: { user: ChatMessage; ai: ChatMessage }) => void
  /** `code` is the backend's error code when there is one (e.g. `PLAN_REQUIRED`,
   * `QUOTA_EXCEEDED`, `RATE_LIMITED`) — undefined for a plain network failure.
   * Callers use it to tell an unretryable failure (a spent quota, a feature
   * outside the plan — retrying can never succeed) from a transient one. */
  onError: (message: string, code?: string) => void
}

/** POST a message and consume the SSE token stream (fetch + ReadableStream;
 * EventSource can't POST or set the auth header). */
export async function streamSessionMessage(
  sessionId: string,
  text: string,
  h: StreamHandlers,
  options?: { voiceId?: string },
): Promise<void> {
  let res: Response
  try {
    res = await fetch(`${BASE}/api/app/tutor/sessions/${sessionId}/messages/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken() ?? ''}` },
      body: JSON.stringify({
        text,
        ...(options?.voiceId ? { voice_id: options.voiceId } : null),
      }),
    })
  } catch {
    h.onError('ارتباط با سرور برقرار نشد.')
    return
  }
  if (!res.ok) {
    // This path never passes through apiFetch, so without this check a 402
    // body would fall straight into the SSE reader below and be parsed as a
    // token stream. The backend charges the quota before opening the stream
    // precisely so a spent quota arrives here as a plain JSON error, readable
    // before any reader.read() call — not as an SSE error frame.
    const body = (await res.json().catch(() => null)) as
      | { error?: ErrorEnvelope; detail?: ErrorEnvelope }
      | null
    const err = body?.error ?? body?.detail ?? {}
    if (res.status === 402) dispatchPaymentRequired(err)
    // Deliberately not thrown: streamSessionMessage never throws (see the
    // network-failure branch above) — TutorPage.send() awaits this without a
    // catch and relies on onError to drop the optimistic bubbles, restore the
    // draft, and offer a retry. Throwing here would silently orphan the UI.
    h.onError(err.message ?? 'ارسال پیام ناموفق بود.', err.code)
    return
  }
  if (!res.body) {
    h.onError('ارسال پیام ناموفق بود.')
    return
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let idx: number
    while ((idx = buf.indexOf('\n\n')) !== -1) {
      const block = buf.slice(0, idx)
      buf = buf.slice(idx + 2)
      const ev = parseSseBlock(block)
      if (!ev) continue
      if (ev.event === 'status') h.onStatus?.((ev.data as { phase: string }).phase)
      else if (ev.event === 'token') h.onToken((ev.data as { delta: string }).delta)
      else if (ev.event === 'done') h.onDone(ev.data as { user: ChatMessage; ai: ChatMessage })
      else if (ev.event === 'error') {
        const errEv = ev.data as { message: string; code?: string }
        h.onError(errEv.message, errEv.code)
      }
    }
  }
}
