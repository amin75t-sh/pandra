import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

/**
 * Typed client for the Level & XP endpoints. Mirrors
 * `backend/app/schemas/progress.py`. Every call is bearer-authenticated; XP is
 * server-authoritative (the client never sends an amount or a correctness claim).
 */
export interface Progress {
  totalXp: number
  currentLevel: number
  levelTitle: string
  levelMinXp: number
  nextLevelMinXp: number | null
  xpToNextLevel: number | null
  currentStreakDays: number
  longestStreakDays: number
  dailyXpEarned: number
  dailyXpCap: number
}

/** Authoritative award payload returned after a validated learning action. */
export interface XpAward {
  eventId: string
  awardedXp: number
  capApplied: boolean
  totalXp: number
  currentLevel: number
  levelMinXp: number
  nextLevelMinXp: number | null
  xpToNextLevel: number | null
  leveledUp: boolean
  dailyXpEarned: number
  dailyXpCap: number
}

export interface XpEventItem {
  eventId: string
  eventType: string
  awardedXp: number
  capApplied: boolean
  createdAt: string
}

export interface QuizAnswerResult {
  correct: boolean
  correctIndex: number
  explanation: string | null
  awards: XpAward[]
}

export interface LessonCompleteResult {
  completed: boolean
  awards: XpAward[]
}

const authHeader = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken() ?? ''}`,
})

/** GET — header + profile progress state. */
export const getProgress = () =>
  apiFetch<Progress>('/api/progress', { headers: authHeader() })

/** GET — recent XP ledger rows for the Progress profile. */
export const listXpEvents = (limit = 20) =>
  apiFetch<{ events: XpEventItem[] }>(`/api/progress/events?limit=${limit}`, {
    headers: authHeader(),
  })

/** POST — submit a quiz answer; the backend grades it and awards XP. */
export const answerQuizQuestion = (
  roadmapId: string, nodeId: string, questionIndex: number, selectedIndex: number,
  attemptId?: string,
) =>
  apiFetch<QuizAnswerResult>(`/api/roadmaps/${roadmapId}/items/${nodeId}/quiz/answer`, {
    method: 'POST',
    body: JSON.stringify({ questionIndex, selectedIndex, attemptId }),
    headers: authHeader(),
  })

/** POST — mark a node's lesson complete; awards lesson_completed once. */
export const completeLessonNode = (roadmapId: string, nodeId: string) =>
  apiFetch<LessonCompleteResult>(`/api/roadmaps/${roadmapId}/items/${nodeId}/complete`, {
    method: 'POST',
    headers: authHeader(),
  })
