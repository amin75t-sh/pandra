import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

/** A subject offered for chat scope, with an availability flag (true when the
 * backend corpus has at least one book of that subject). */
export interface SubjectInfo {
  subject: string // Persian label, e.g. "شیمی"
  subject_en: string // english id, e.g. "chemistry"
  available: boolean
}

/** One per-subject conversation. */
export interface ChatSession {
  id: string
  subject: string
  title: string | null
  created_at: string | null
}

export interface ChatMessage {
  author: 'ai' | 'user'
  text: string
  session_id?: string | null
}

/** Subjects the selector renders. */
export const fetchSubjects = () =>
  apiFetch<{ subjects: SubjectInfo[] }>('/api/app/tutor/subjects', {
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })

/** List the user's existing per-subject conversations. */
export const listSessions = () =>
  apiFetch<{ sessions: ChatSession[] }>('/api/app/tutor/sessions', {
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })

/** Get-or-create the user's session for a subject (idempotent). Accepts either
 * the Persian label or the english id; the backend normalizes to Persian. */
export const createSession = (subject: string) =>
  apiFetch<ChatSession>('/api/app/tutor/sessions', {
    method: 'POST',
    body: JSON.stringify({ subject }),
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
