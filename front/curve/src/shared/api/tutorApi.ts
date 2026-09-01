import { apiFetch, BASE } from './client'
import { getToken } from '../../utils/storage'

/** A subject offered for chat scope, with an availability flag (true when the
 * backend corpus has at least one book of that subject). */
export interface SubjectInfo {
  subject: string // Persian label, e.g. "شیمی"
  subject_en: string // english id, e.g. "chemistry"
  available: boolean
}

/** One conversation. The subject is fixed for the chat's whole life; the
 * summary fields exist for the history list and are derived server-side. */
export interface ChatSession {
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

export interface ChatMessage {
  author: 'ai' | 'user'
  text: string
  id?: string | null
  session_id?: string | null
  answer_meta?: AnswerMeta | null
  evidence?: Evidence
  next_actions?: NextAction[]
  suggested_roadmap?: RoadmapSuggestion | null
  quiz?: QuizQuestion | null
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

/** Send a message; the reply is scoped to the session's subject. */
export const postSessionMessage = (sessionId: string, text: string) =>
  apiFetch<{ user: ChatMessage; ai: ChatMessage }>(
    `/api/app/tutor/sessions/${sessionId}/messages`,
    {
      method: 'POST',
      body: JSON.stringify({ text }),
      headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    },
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
  onError: (message: string) => void
}

/** POST a message and consume the SSE token stream (fetch + ReadableStream;
 * EventSource can't POST or set the auth header). */
export async function streamSessionMessage(
  sessionId: string,
  text: string,
  h: StreamHandlers,
): Promise<void> {
  let res: Response
  try {
    res = await fetch(`${BASE}/api/app/tutor/sessions/${sessionId}/messages/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken() ?? ''}` },
      body: JSON.stringify({ text }),
    })
  } catch {
    h.onError('ارتباط با سرور برقرار نشد.')
    return
  }
  if (!res.ok || !res.body) {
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
      else if (ev.event === 'error') h.onError((ev.data as { message: string }).message)
    }
  }
}
