import { getToken } from '../../utils/storage'
import { apiFetch } from './client'
import type { ChatMessage, ChatSession } from './tutorApi'

export interface StepRef {
  message_id: string
  question_id: string
  step_id?: string
}
export interface TurnRequest {
  request_id: string
  session_id?: string
  expected_revision?: number
  text: string
  attachment_id?: string
  voice_id?: string
  manual_subject?: string
  focus?: StepRef
  correction_of?: string
  visit_id?: string
}
export type Completed = { status: 'done'; session: ChatSession; user: ChatMessage; ai: ChatMessage }
export type Waiting = { status: 'needs_subject' | 'mismatch'; choices: string[]; current?: string }
export type TurnResult = Completed | Waiting | { status: 'processing'; request_id: string }
const headers = () => ({ Authorization: 'Bearer ' + getToken() })
const base = '/api/app/tutor/'
export const submitTurn = (request: TurnRequest, signal: AbortSignal) =>
  apiFetch<TurnResult>(base + 'turns', {
    headers: headers(),
    method: 'POST',
    body: JSON.stringify(request),
    signal,
    timeoutMs: 120000,
  })
export const readTurn = (id: string, signal: AbortSignal) =>
  apiFetch<TurnResult>(base + 'turns/' + encodeURIComponent(id), { headers: headers(), signal })
export const switchSubject = (id: string, subject: string, expected_revision: number, signal: AbortSignal) =>
  apiFetch<ChatSession>(base + 'sessions/' + encodeURIComponent(id) + '/subject', {
    headers: headers(),
    method: 'PATCH',
    body: JSON.stringify({ subject, expected_revision }),
    signal,
  })
