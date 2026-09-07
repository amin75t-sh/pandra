/**
 * Types mirroring `backend/app/schemas/adaptive_learning.py` and
 * `backend/app/schemas/catalog.py` — the backend is the source of truth, so
 * field names/shapes match it exactly (no parallel frontend contract).
 */

// ---- scope (v1: topic only — subject/multi_subject are disabled, "به‌زودی") -------
export type LearningScope = 'topic' | 'subject' | 'multi_subject'

// ---- catalog ----------------------------------------------------------------
export interface CatalogChapter {
  chapter_id: string
  title: string
}

export interface CatalogBook {
  book_id: string
  book: string
  subject: string
  grade: string
  grade_label: string
  /** Set for کمک‌درسی guides; the official textbook leaves it null. */
  publisher: string | null
  is_official: boolean
  chapters: CatalogChapter[]
}

export interface CatalogResponse {
  books: CatalogBook[]
}

// ---- session ------------------------------------------------------------------
export type SessionStatus =
  | 'draft' | 'diagnostic' | 'roadmap_generating' | 'roadmap_review' | 'active'
  | 'assessment' | 'adaptation_review' | 'completed' | 'action_required'

export type DeclaredLevel = 'weak' | 'average' | 'strong'
export type SessionGoal = 'learn' | 'remediate' | 'exam_review'
export type TimeBudgetMinutes = 30 | 60 | 90

export interface CreateSessionInput {
  book_id: string
  chapter_id: string
  topic_id: string
  goal: SessionGoal
  time_budget_minutes: TimeBudgetMinutes
  target_date?: string
  declared_level?: DeclaredLevel
}

export interface SessionResponse {
  id: string
  book_id: string
  chapter_id: string
  topic_id: string
  goal: SessionGoal
  time_budget_minutes: number
  target_date: string | null
  declared_level: DeclaredLevel | null
  status: SessionStatus
  current_roadmap_version_id: string | null
  roadmap_version: number
  created_at: string
}

// ---- diagnostic -----------------------------------------------------------------
export interface DiagnosticSkipRequest {
  declared_level: DeclaredLevel
}

export type DiagnosticQuestionType = 'multiple_choice' | 'boolean' | 'numeric' | 'short_answer'

export interface DiagnosticQuestionOut {
  id: string
  skill_id: string
  type: DiagnosticQuestionType
  prompt: string
  options: string[]
}

export interface DiagnosticResponse {
  id: string
  questions: DiagnosticQuestionOut[]
}

export interface DiagnosticAnswer {
  question_id: string
  answer: unknown
}

export interface DiagnosticSubmitRequest {
  answers: DiagnosticAnswer[]
}

export interface SkillResult {
  skill_id: string
  score: number
  confidence: number
}

export interface DiagnosticResultResponse {
  id: string
  skills: SkillResult[]
  status: SessionStatus
}

// ---- roadmap versions -------------------------------------------------------------
export type NodeType = 'learn' | 'practice' | 'review' | 'assessment'
export type NodeStatus = 'locked' | 'ready' | 'in_progress' | 'completed' | 'needs_review'

export interface RoadmapNodeOut {
  id: string
  node_key: string
  order: number
  skill_ids: string[]
  target_skill_id: string
  prerequisite_skill_ids: string[]
  learning_objective: string
  node_type: NodeType
  estimated_minutes: number
  prerequisites: string[]
  mastery_target: number
  status: NodeStatus
}

export interface RoadmapVersionResponse {
  id: string
  session_id: string
  version: number
  source: 'generated' | 'adapted'
  status: 'preview' | 'active' | 'archived'
  total_minutes: number
  nodes: RoadmapNodeOut[]
}

export interface ActivateRoadmapRequest {
  version_id: string
  expected_version: number
}

// ---- staged lessons ------------------------------------------------------------------
export interface LessonStageOut {
  id: string
  order: number
  kind: string
  content: Record<string, unknown>
  status: string
  source_chunk_ids: string[]
}

export interface SourcePackEntry {
  chunk_id: string
  book: string | null
  chapter: string | null
  page_start: number | null
  page_end: number | null
}

export interface LessonVersionResponse {
  id: string
  node_id: string
  version: number
  status: string
  stages: LessonStageOut[]
  source_pack: SourcePackEntry[]
}

export interface SubmitAttemptRequest {
  answer: Record<string, unknown>
}

export interface MasteryEvidenceOut {
  kind: string
  result_percent: number
}

export type AttemptNextAction = 'continue' | 'hint' | 'simpler_explanation' | 'remedial_stage'

export interface AttemptResultResponse {
  stage_id: string
  is_correct: boolean
  next_action: AttemptNextAction
  attempt_number: number
  mastery_evidence: MasteryEvidenceOut | null
  stage_status: string
  node_status: NodeStatus
  next_node_id: string | null
  session_status: SessionStatus
}

export interface StageTransitionResponse {
  stage_status: string
  node_status: NodeStatus
  next_node_id: string | null
  session_status: SessionStatus
}

// ---- adaptation proposals -----------------------------------------------------------
export type AdaptationOperationType = 'add_node' | 'remove_node' | 'move_node' | 'change_duration'

export interface AdaptationOperationOut {
  id: string
  type: AdaptationOperationType
  reason: string
  time_delta_minutes: number
  skill_id: string | null
  node_id: string | null
  before_node_id: string | null
  node: Record<string, unknown> | null
  new_order: number | null
  delta_minutes: number | null
}

export type ProposalStatus = 'pending' | 'applied' | 'rejected'

export interface AdaptationProposalResponse {
  id: string
  session_id: string
  status: ProposalStatus
  operations: AdaptationOperationOut[]
}

export interface ApplyProposalRequest {
  operation_ids: string[]
  expected_version: number
}

// ---- generation jobs ------------------------------------------------------------------
export type JobStatus =
  | 'queued' | 'retrieving_sources' | 'generating' | 'validating' | 'retrying'
  | 'succeeded' | 'failed'

export interface GenerationJobResponse {
  id: string
  kind: string
  status: JobStatus
  progress_percent: number
  error_code: string | null
  created_at: string
  updated_at: string
}

// ---- UI-only: roadmap-step bookmark state --------------------------------------
export type LearningNodeState = 'locked' | 'active' | 'complete' | 'review'
