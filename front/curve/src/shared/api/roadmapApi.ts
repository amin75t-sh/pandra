import { apiFetch } from './client'
import { getToken } from '../../utils/storage'

/**
 * Typed client for the existing backend Roadmap Module (`/api/roadmaps`).
 * Types mirror `backend/app/schemas/roadmaps.py` — the backend is the source of
 * truth, so field names/shapes match it exactly (no parallel frontend contract).
 *
 * Creation uses the two-phase structure-first flow (fast first paint, robust):
 *   POST /generate/structure  -> pending nodes
 *   POST /items/{id}/detail   -> hydrate one node on open
 * The SSE streaming endpoint exists too but structure-first is simpler to
 * integrate reliably from fetch, so it's the default here.
 */

// ---- shared shapes ----------------------------------------------------------
export interface DetectedScope {
  chapter?: string | null
  lesson?: string | null
  topic?: string | null
}

export interface RagFilters {
  subject?: string | null
  book?: string | null
  grade?: string | null
  chapter?: string | null
  lesson?: string | null
  topic?: string | null
}

export interface RagTask {
  action: string
  retrieval_query: string
  retrieval_queries: string[]
  filters: RagFilters
  instruction_for_click: string
}

// ---- roadmap list/detail ----------------------------------------------------
export interface RoadmapListItem {
  roadmap_id: string
  roadmap_title: string
  level: string
  user_request: string
  selected_book: string | null
  selected_grade: string | null
  created_at: string
  /** Steps in the roadmap and how many the learner has finished. */
  node_count?: number
  completed_count?: number
  needs_rebuild?: boolean
  replacement_roadmap_id?: string | null
}

export interface RoadmapNode {
  id: string
  node_key: string
  order: number
  header: string
  /** Freeform LLM-authored short title for UI display; empty on nodes created
   * before this field existed. Prefer this over `header` when rendering —
   * `header` stays grounding-validated (and can read stiffly) for internal use. */
  display_title?: string
  description: string
  learning_goal: string
  prerequisites: string[]
  estimated_difficulty: 'easy' | 'medium' | 'hard'
  content_types_to_retrieve: string[]
  rag_task: RagTask | null
  completion_check: string
  detail_status: string // "ready" | "pending"
  canonical_topic?: string
  evidence_group_ids?: string[]
  source_chunk_ids?: string[]
  source_scope?: Record<string, unknown>
  coverage_score?: number
  coverage_status?: string | null
  coverage_version?: number
  /** The learner finished this step's lesson. Steps unlock one at a time. */
  completed?: boolean
  /** A lesson was already generated for it: it stays open even ahead of the
   * current step, so nothing a learner already reached gets locked. */
  has_lesson?: boolean
  /** Its quiz was already generated: reopening it costs nothing. */
  has_quiz?: boolean
}

export interface Roadmap {
  roadmap_id: string
  type: string
  user_request: string
  detected_subject: string | null
  detected_book: string | null
  detected_grade: string | null
  detected_scope: DetectedScope
  roadmap_title: string
  roadmap_summary: string
  level: string
  nodes: RoadmapNode[]
  next_action_label: string | null
  needs_rebuild: boolean
  replacement_roadmap_id: string | null
}

export interface RoadmapStructureNode {
  id: string
  node_key: string
  order: number
  header: string
  display_title?: string
  estimated_difficulty: 'easy' | 'medium' | 'hard'
  filters: RagFilters
  detail_status: string
  canonical_topic?: string
  evidence_group_ids?: string[]
  source_chunk_ids?: string[]
  source_scope?: Record<string, unknown>
  coverage_score?: number
  coverage_status?: string | null
  coverage_version?: number
}

export interface RoadmapStructure {
  roadmap_id: string
  type: string
  user_request: string
  detected_subject: string | null
  detected_book: string | null
  detected_grade: string | null
  detected_scope: DetectedScope
  roadmap_title: string
  roadmap_summary: string
  level: string
  nodes: RoadmapStructureNode[]
  next_action_label: string | null
  needs_rebuild: boolean
  replacement_roadmap_id: string | null
}

export interface RoadmapRebuildResponse {
  legacy_roadmap_id: string
  replacement_roadmap_id: string
  status: 'completed'
}

// ---- lesson -----------------------------------------------------------------
export interface LessonStep {
  step_number: number
  header: string
  explanation: string
  source_chunk_ids: string[]
}

export interface LessonSource {
  book?: string | null
  grade?: string | null
  chapter?: string | null
  section_title?: string | null
  page_start?: number | null
  page_end?: number | null
  chunk_id: string
}

export interface EvidenceMapEntry {
  lesson_step_number: number
  supported_by_chunk_ids: string[]
}

export interface NextAction {
  label: string
  next_roadmap_item_id?: string | null
}

export interface Lesson {
  lesson_id: string
  type: string
  roadmap_item_id: string
  title: string
  student_level: string
  short_intro: string
  lesson_steps: LessonStep[]
  formula_box: Record<string, unknown> | null
  worked_example: Record<string, unknown> | null
  common_mistakes: unknown[]
  quick_check: Record<string, unknown> | null
  sources: LessonSource[]
  evidence_map: EvidenceMapEntry[]
  next_action: NextAction | null
  context_status: 'sufficient' | 'partial' | 'insufficient'
  grounding_status: 'fully_grounded' | 'partially_grounded' | 'not_enough_rag_context'
  rag_context_request: Record<string, unknown> | null
  suggested_retrieval_queries: string[]
}

export interface GenerateRoadmapRequest {
  user_request: string
  role?: string
  selected_book?: string | null
  selected_grade?: string | null
  session_id?: string | null
}

// ---- auth header ------------------------------------------------------------
const authHeader = (): Record<string, string> => ({
  Authorization: `Bearer ${getToken() ?? ''}`,
})

// ---- endpoints --------------------------------------------------------------
/** GET /api/roadmaps — the current user's roadmaps (auth-scoped by backend). */
export const listRoadmaps = () =>
  apiFetch<RoadmapListItem[]>('/api/roadmaps', { headers: authHeader() })

/** GET /api/roadmaps/{id} — full roadmap with nodes. */
export const getRoadmap = (roadmapId: string) =>
  apiFetch<Roadmap>(`/api/roadmaps/${roadmapId}`, { headers: authHeader() })

/** DELETE /api/roadmaps/{id} — remove one of the current user's own roadmaps
 * (with its nodes, lessons and quizzes). 204, so there is no response body. */
export const deleteRoadmap = (roadmapId: string) =>
  apiFetch<void>(`/api/roadmaps/${roadmapId}`, {
    method: 'DELETE',
    headers: authHeader(),
  })

/** POST /api/roadmaps/{id}/rebuild — create/read an evidence-backed replacement. */
export const rebuildRoadmap = (roadmapId: string) =>
  apiFetch<RoadmapRebuildResponse>(`/api/roadmaps/${roadmapId}/rebuild`, {
    method: 'POST',
    headers: authHeader(),
  })

/** POST /api/roadmaps/generate/structure — fast structure-first creation. */
export const generateRoadmapStructure = (body: GenerateRoadmapRequest) =>
  apiFetch<RoadmapStructure>('/api/roadmaps/generate/structure', {
    method: 'POST',
    body: JSON.stringify({ role: 'student', ...body }),
    headers: authHeader(),
  })

/** POST /api/roadmaps/{id}/items/{nodeId}/detail — hydrate a pending node. */
export const hydrateNodeDetail = (roadmapId: string, nodeId: string) =>
  apiFetch<RoadmapNode>(`/api/roadmaps/${roadmapId}/items/${nodeId}/detail`, {
    method: 'POST',
    headers: authHeader(),
  })

/** POST /api/roadmaps/{id}/items/{nodeId}/lesson — generate (or fetch cached). */
export const generateLesson = (roadmapId: string, nodeId: string, regenerate = false) =>
  apiFetch<Lesson>(`/api/roadmaps/${roadmapId}/items/${nodeId}/lesson`, {
    method: 'POST',
    body: JSON.stringify({ regenerate }),
    headers: authHeader(),
  })

/** GET /api/roadmaps/{id}/items/{nodeId}/lesson — a previously saved lesson. */
export const getLesson = (roadmapId: string, nodeId: string) =>
  apiFetch<Lesson>(`/api/roadmaps/${roadmapId}/items/${nodeId}/lesson`, {
    headers: authHeader(),
  })
