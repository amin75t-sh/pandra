import { apiFetch, BASE } from './client'
import { getToken } from '../../utils/storage'

/**
 * Typed client for /api/final-exams. Mirrors `backend/app/schemas/final_exam.py`
 * field for field. Official answers only ever arrive through `revealAnswer` or an
 * attempt whose question is already revealed — the server enforces it.
 */
export type Track = 'riazi' | 'tajrobi' | 'ensani'

export interface TextbookRef { book: string; grade: number; chapter: number | null; page: number }

export interface FinalExamAnswer {
  officialAnswerMd: string
  explanationMd: string | null
  textbookRefs: TextbookRef[]
}

export interface AttemptQuestion {
  id: string
  label: string
  bodyMd: string
  /** API paths (`/api/final-exams/figures/...`), fetched with the token — see fetchFigureBlobUrl. */
  figures: string[]
  maxScore: number
  revealed: boolean
  selfScore: number | null
  answer: FinalExamAnswer | null
  /** Hidden after reports: bodyMd is "" and figures is []. */
  underReview: boolean
}

export interface FinalExamAttempt {
  id: string
  mode: 'exam' | 'chapter'
  examId: string | null
  titleFa: string
  sessionLabel: string | null
  subject: string
  chapter: number | null
  durationMinutes: number | null
  startedAt: string
  finishedAt: string | null
  gradedAt: string | null
  totalScore: number
  maxTotal: number
  questions: AttemptQuestion[]
}

export interface CatalogExam {
  id: string
  sessionLabel: string
  year: number
  durationMinutes: number
  totalScore: number
  questionCount: number
  isFree: boolean
  isFreePick: boolean
  locked: boolean
  tracks: string[]
  lastAttempt: { id: string; totalScore: number; gradedAt: string | null } | null
}

export interface CatalogSubject {
  subject: string
  titleFa: string
  exams: CatalogExam[]
  chapters: { chapter: number; questionCount: number }[]
  freePickExamId: string | null
  canPickFree: boolean
  chaptersLocked: boolean
}

export interface FinalExamCatalog { subjects: CatalogSubject[] }

const authHeader = (): Record<string, string> => ({ Authorization: `Bearer ${getToken() ?? ''}` })
const P = '/api/final-exams'

export const getFinalExamCatalog = (track: Track | null) =>
  apiFetch<FinalExamCatalog>(`${P}/catalog${track ? `?track=${track}` : ''}`, { headers: authHeader() })

/** A paid exam's first open is the one charged call; a 402 opens the upgrade sheet by itself. */
export const startExamAttempt = (examId: string) =>
  apiFetch<FinalExamAttempt>(`${P}/${examId}/attempts`, { method: 'POST', headers: authHeader() })

export const startChapterAttempt = (subject: string, chapter: number) =>
  apiFetch<FinalExamAttempt>(`${P}/chapter-attempts`, {
    method: 'POST', body: JSON.stringify({ subject, chapter }), headers: authHeader(),
  })

export const getAttempt = (id: string) =>
  apiFetch<FinalExamAttempt>(`${P}/attempts/${id}`, { headers: authHeader() })

export const finishAttempt = (id: string) =>
  apiFetch<FinalExamAttempt>(`${P}/attempts/${id}/finish`, { method: 'POST', headers: authHeader() })

export const revealAnswer = (id: string, questionId: string) =>
  apiFetch<FinalExamAnswer>(`${P}/attempts/${id}/questions/${questionId}/reveal`, {
    method: 'POST', headers: authHeader(),
  })

export const saveScores = (id: string, scores: Record<string, number>) =>
  apiFetch<FinalExamAttempt>(`${P}/attempts/${id}/scores`, {
    method: 'PUT', body: JSON.stringify({ scores }), headers: authHeader(),
  })

/** `<img src>` cannot carry the bearer token, so figures come down as blobs. Caller revokes. */
export async function fetchFigureBlobUrl(path: string): Promise<string> {
  const res = await fetch(BASE + path, { headers: authHeader() })
  if (!res.ok) throw new Error(`figure ${res.status}`)
  return URL.createObjectURL(await res.blob())
}

export type ReportReason = 'text' | 'answer' | 'score' | 'figure' | 'other'

/** Choose this exam as the learner's one free exam for its subject (permanent). */
export const pickFreeExam = (examId: string) =>
  apiFetch<{ subject: string; examId: string }>(`${P}/${examId}/free-pick`, {
    method: 'POST', headers: authHeader(),
  })

export const reportQuestion = (attemptId: string, questionId: string, reason: ReportReason, note = '') =>
  apiFetch<{ reported: boolean; alreadyReported: boolean }>(
    `${P}/attempts/${attemptId}/questions/${questionId}/report`, {
      method: 'POST', body: JSON.stringify({ reason, note }), headers: authHeader(),
    })
