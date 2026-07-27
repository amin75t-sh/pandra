import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

/**
 * Typed client for the per-node quiz endpoints (`/api/roadmaps/{id}/items/{nodeId}/quiz`).
 * Types mirror `backend/app/schemas/roadmaps.py::QuizOutput`.
 */
export interface QuizQuestion {
  question: string
  options: string[]
  correct_index: number
  explanation: string
  difficulty: 'easy' | 'medium' | 'hard'
  source_chunk_ids: string[]
}

export interface Quiz {
  type: 'roadmap_item_quiz'
  roadmap_item_id: string
  questions: QuizQuestion[]
  context_status: 'sufficient' | 'partial' | 'insufficient'
  grounding_status: 'fully_grounded' | 'partially_grounded' | 'not_enough_rag_context'
  suggested_retrieval_queries: string[]
}

const authHeader = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken() ?? ''}`,
})

/** POST — generate (or return the cached) quiz for a roadmap node. */
export const generateNodeQuiz = (roadmapId: string, nodeId: string, regenerate = false) =>
  apiFetch<Quiz>(`/api/roadmaps/${roadmapId}/items/${nodeId}/quiz`, {
    method: 'POST',
    body: JSON.stringify({ regenerate }),
    headers: authHeader(),
  })

/** GET — a previously saved quiz for a roadmap node. */
export const getNodeQuiz = (roadmapId: string, nodeId: string) =>
  apiFetch<Quiz>(`/api/roadmaps/${roadmapId}/items/${nodeId}/quiz`, {
    headers: authHeader(),
  })
