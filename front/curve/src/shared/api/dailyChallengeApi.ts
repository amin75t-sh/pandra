import { apiFetch } from './client'
import { getToken } from '../../utils/storage'
import type { XpAward } from './progressApi'

/**
 * Typed client for the Daily Challenge endpoints. Mirrors
 * `backend/app/schemas/daily_challenge.py`. Correctness is always graded
 * server-side — a question's `correctIndex` only appears in the response
 * AFTER that position has been answered.
 */
export interface DailyChallengeItem {
  position: number
  question: string
  options: string[]
  source: 'recent' | 'weak_topic'
  answered: boolean
  selectedIndex: number | null
  correct: boolean | null
}

export interface DailyChallenge {
  available: boolean
  id: string | null
  items: DailyChallengeItem[]
  completed: boolean
}

export interface DailyChallengeAnswerResult {
  position: number
  correct: boolean
  correctIndex: number
  explanation: string | null
  completed: boolean
  awards: XpAward[]
}

const authHeader = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken() ?? ''}`,
})

/** GET — today's challenge, or `{available: false}` if the nightly batch hasn't generated one yet. */
export const getDailyChallenge = () =>
  apiFetch<DailyChallenge>('/api/daily-challenge', { headers: authHeader() })

/** POST — submit one answer; once all 3 positions are answered the backend awards XP once. */
export const answerDailyChallenge = (challengeId: string, position: number, selectedIndex: number) =>
  apiFetch<DailyChallengeAnswerResult>(`/api/daily-challenge/${challengeId}/answers`, {
    method: 'POST',
    body: JSON.stringify({ position, selectedIndex }),
    headers: authHeader(),
  })
