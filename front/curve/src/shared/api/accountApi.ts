import { apiFetch } from './client'
import { getToken } from '../../utils/storage'
import type { XpAward } from './progressApi'

/**
 * Typed client for the profile surfaces. Mirrors `backend/app/schemas/account.py`.
 * These endpoints replaced the frontend's `mockData.ts`: settings, focus
 * sessions, notifications, achievements, quiz results and the profile aggregate.
 * Every call is bearer-authenticated and scoped server-side to the caller.
 */

// ---- settings ---------------------------------------------------------------
export interface AppSettings {
  dailyGoalMinutes: number
  smartReminders: boolean
  language: string
  shareProgress: boolean
  avatarId: string
}

// ---- focus ------------------------------------------------------------------
export type FocusStatus = 'running' | 'paused' | 'completed' | 'abandoned'

export interface FocusSession {
  id: string
  topic: string
  goal: string | null
  plannedSeconds: number
  elapsedSeconds: number
  status: FocusStatus
  startedAt: string
  endedAt: string | null
  /** Present only on the transition into `completed`. */
  awards: XpAward[]
}

export interface FocusSummary {
  totalSeconds: number
  todaySeconds: number
  completedSessions: number
}

// ---- notifications ----------------------------------------------------------
export interface AppNotification {
  id: string
  type: string
  title: string
  body: string | null
  payload: Record<string, unknown> | null
  read: boolean
  createdAt: string
}

export interface NotificationList {
  notifications: AppNotification[]
  unreadCount: number
}

// ---- achievements -----------------------------------------------------------
export interface Achievement {
  code: string
  label: string
  icon: string
  earned: boolean
  earnedAt: string | null
}

export interface AchievementList {
  achievements: Achievement[]
  earnedCount: number
  totalCount: number
}

// ---- quiz results -----------------------------------------------------------
export interface QuizResultInput {
  roadmapId?: string | null
  nodeId?: string | null
  subject?: string | null
  totalQuestions: number
  correctCount: number
  durationSeconds?: number | null
  strengths?: string[]
  weaknesses?: string[]
  recommendation?: string | null
}

export interface QuizResult {
  id: string
  roadmapId: string | null
  nodeId: string | null
  subject: string | null
  totalQuestions: number
  correctCount: number
  /** 0–100, derived server-side from correct/total. */
  score: number
  durationSeconds: number | null
  strengths: string[]
  weaknesses: string[]
  recommendation: string | null
  createdAt: string
}

// ---- profile ----------------------------------------------------------------
export interface ProfileStat {
  icon: string
  value: string
  label: string
}

export interface ProfileActivity {
  icon: string
  title: string
  createdAt: string
  xp: number
}

export interface Profile {
  userId: string
  displayName: string | null
  grade: string | null
  field: string | null
  avatarId: string
  totalXp: number
  currentLevel: number
  levelTitle: string
  levelMinXp: number
  nextLevelMinXp: number | null
  xpToNextLevel: number | null
  currentStreakDays: number
  longestStreakDays: number
  stats: ProfileStat[]
  achievements: Achievement[]
  earnedAchievementCount: number
  totalAchievementCount: number
  activities: ProfileActivity[]
}

const authHeader = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken() ?? ''}`,
})

// ---- settings ---------------------------------------------------------------
export const getSettings = () =>
  apiFetch<AppSettings>('/api/app/settings', { headers: authHeader() })

/** PATCH — only the fields you pass are changed. */
export const updateSettings = (patch: Partial<AppSettings>) =>
  apiFetch<AppSettings>('/api/app/settings', {
    method: 'PATCH',
    body: JSON.stringify(patch),
    headers: authHeader(),
  })

// ---- focus ------------------------------------------------------------------
export const startFocusSession = (topic: string, goal: string | null, plannedSeconds: number) =>
  apiFetch<FocusSession>('/api/app/focus/sessions', {
    method: 'POST',
    body: JSON.stringify({ topic, goal, plannedSeconds }),
    headers: authHeader(),
  })

/** PATCH — advance the timer state machine. Completing awards XP once. */
export const updateFocusSession = (
  id: string,
  patch: { status?: FocusStatus; elapsedSeconds?: number },
) =>
  apiFetch<FocusSession>(`/api/app/focus/sessions/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
    headers: authHeader(),
  })

export const getFocusSummary = () =>
  apiFetch<FocusSummary>('/api/app/focus/summary', { headers: authHeader() })

export const listFocusSessions = (limit = 20) =>
  apiFetch<{ sessions: FocusSession[] }>(`/api/app/focus/sessions?limit=${limit}`, {
    headers: authHeader(),
  })

// ---- notifications ----------------------------------------------------------
export const listNotifications = (limit = 30) =>
  apiFetch<NotificationList>(`/api/app/notifications?limit=${limit}`, {
    headers: authHeader(),
  })

export const markNotificationRead = (id: string) =>
  apiFetch<AppNotification>(`/api/app/notifications/${id}/read`, {
    method: 'POST',
    headers: authHeader(),
  })

/**
 * Tell the backend a finished roadmap/lesson is actually on screen. This is
 * what stops the delayed "it's ready" push for something the learner already
 * opened — the server cannot tell a rendered response from a closed app.
 */
export const markGenerationSeen = (body: { roadmapId: string; nodeId?: string }) =>
  apiFetch<{ read: number }>('/api/app/notifications/seen', {
    method: 'POST',
    body: JSON.stringify({ roadmap_id: body.roadmapId, node_id: body.nodeId }),
    headers: authHeader(),
  })

export const markAllNotificationsRead = () =>
  apiFetch<NotificationList>('/api/app/notifications/read-all', {
    method: 'POST',
    headers: authHeader(),
  })

export const deleteNotification = (id: string) =>
  apiFetch<null>(`/api/app/notifications/${id}`, {
    method: 'DELETE',
    headers: authHeader(),
  })

/**
 * A win-back message was opened. Fire-and-forget: the click is a metric, and
 * losing it must never block the screen the learner asked for.
 */
export const reportWinbackClick = (sendId: string) =>
  apiFetch<null>(`/api/app/winback/click/${sendId}`, {
    method: 'POST',
    headers: authHeader(),
  })

/**
 * Pushes and inbox cards append `?wb=<send_id>` to the path they open. Report
 * it once, then strip the parameter so a refresh does not count a second click.
 */
export function consumeWinbackParam(): void {
  const params = new URLSearchParams(window.location.search)
  const sendId = params.get('wb')
  if (!sendId) return
  void reportWinbackClick(sendId).catch(() => {})
  params.delete('wb')
  const query = params.toString()
  window.history.replaceState(
    {},
    '',
    window.location.pathname + (query ? `?${query}` : '') + window.location.hash,
  )
}

// ---- achievements -----------------------------------------------------------
export const listAchievements = () =>
  apiFetch<AchievementList>('/api/app/achievements', { headers: authHeader() })

// ---- quiz results -----------------------------------------------------------
export const recordQuizResult = (input: QuizResultInput) =>
  apiFetch<QuizResult>('/api/app/quiz-results', {
    method: 'POST',
    body: JSON.stringify(input),
    headers: authHeader(),
  })

export const listQuizResults = (limit = 20) =>
  apiFetch<{ results: QuizResult[] }>(`/api/app/quiz-results?limit=${limit}`, {
    headers: authHeader(),
  })

// ---- profile ----------------------------------------------------------------
export const getProfile = () =>
  apiFetch<Profile>('/api/app/profile', { headers: authHeader() })
