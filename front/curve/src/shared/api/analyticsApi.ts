import { BASE, apiFetch } from './client'
import { getToken } from '../../utils/storage'

export type ClientAnalyticsEvent =
  | 'profile_viewed' | 'grade_selected' | 'upload_attempt' | 'upload_error'
  | 'first_step_seen' | 'step_opened' | 'card_opened' | 'solution_opened'
  | 'tutor_entered'
  | 'send_attempt'
  | 'send_error'
  | 'answer_display_started'
  | 'answer_display_completed'
  | 'got_answer'
  | 'welcome_gift_seen'

export interface TrackEventOptions {
  session_id?: string
  message_id?: string
  meta?: Record<string, string | number | boolean | null>
  client_event_id?: string
  occurred_at?: string
}

/** Fire-and-forget client-side analytics event (never blocks or breaks a UI). */
export function trackEvent(event_type: ClientAnalyticsEvent, opts: TrackEventOptions = {}): void {
  const token = getToken()
  if (!token) return
  void fetch(BASE + '/api/app/analytics/events', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ event_type, ...opts }),
  }).catch(() => { /* analytics must never surface an error to the learner */ })
}

/** Optional post-first-answer survey answer (one per learner). */
export function submitAnswerFeedback(reason: string, opts: {
  free_text?: string
  session_id?: string
  message_id?: string
} = {}): Promise<{ status: string }> {
  return apiFetch('/api/app/feedback/after-first-answer', {
    method: 'POST',
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    body: JSON.stringify({ reason, ...opts }),
  })
}


/** Independent marketing-SMS consent (never implied by phone login). */
export function getSmsConsent(): Promise<{
  status: boolean
  consented_at?: string | null
  revoked_at?: string | null
}> {
  return apiFetch('/api/app/marketing/sms-consent', {
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
  })
}

export function setSmsConsent(status: boolean): Promise<{ status: boolean; updated: boolean }> {
  return apiFetch('/api/app/marketing/sms-consent', {
    method: 'POST',
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    body: JSON.stringify({ status, source: 'settings' }),
  })
}
