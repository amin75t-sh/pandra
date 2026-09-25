/**
 * Pure mappers from the AdaptiveLearning backend contract to UI-ready shapes.
 * Side-effect free so they can be checked deterministically (see
 * `scripts/api-mapping-check.ts`) without a browser.
 */
import { toFa } from '../../utils/faDigits.ts'
import type {
  AdaptationOperationOut,
  CatalogBook,
  CatalogResponse,
  GenerationJobResponse,
  JobStatus,
  LearningNodeState,
  LessonStageOut,
  NodeStatus,
  NodeType,
  RoadmapNodeOut,
  SessionResponse,
  SessionStatus,
  SourcePackEntry,
} from '../types/adaptiveLearning'

// ---- catalog -> wizard options ------------------------------------------------
export interface BookOption {
  value: string
  label: string
}

/** Books collapsed to `{value, label}` select options, e.g. "ریاضی ۳ (دوازدهم)".
 * A title+grade pair is not unique — the official فارسی ۲ and the گاج کمک‌درسی
 * guide render identically — so colliding labels get a publisher suffix rather
 * than leaving the learner to guess which of two identical rows to pick. */
export function mapCatalogToBookOptions(catalog: CatalogResponse): BookOption[] {
  const base = (b: CatalogBook) => `${b.book} (${b.grade_label})`
  const seen = new Map<string, number>()
  for (const b of catalog.books) seen.set(base(b), (seen.get(base(b)) ?? 0) + 1)
  return catalog.books.map((b) => {
    const label = base(b)
    if ((seen.get(label) ?? 0) < 2) return { value: b.book_id, label }
    const qualifier = b.publisher ?? (b.is_official ? 'کتاب درسی' : null)
    return { value: b.book_id, label: qualifier ? `${label} — ${qualifier}` : label }
  })
}

/** Chapters for one already-selected book, or [] if the book has no verified
 * structure yet (never invent chapters — see ai/config/books.py). */
export function chaptersForBook(catalog: CatalogResponse, bookId: string): BookOption[] {
  const book = catalog.books.find((b) => b.book_id === bookId)
  return (book?.chapters ?? []).map((c) => ({ value: c.chapter_id, label: c.title }))
}

// ---- generation job -> Persian status message --------------------------------
export const JOB_STATUS_LABEL: Record<JobStatus, string> = {
  queued: 'در صف تولید محتوا…',
  retrieving_sources: 'در حال جست‌وجوی منابع کتاب…',
  generating: 'در حال ساخت محتوا…',
  validating: 'در حال بررسی صحت محتوا…',
  retrying: 'تلاش دوباره برای ساخت محتوا…',
  succeeded: 'آماده شد',
  failed: 'ساخت محتوا ناموفق بود',
}

const PLANNER_OUTPUT_ERRORS = new Set(['LLM_EMPTY_RESPONSE', 'LLM_INVALID_JSON'])
const PLANNER_OUTPUT_MESSAGE = 'پاسخ سرویس هوش مصنوعی کامل نبود. چند لحظه دیگر دوباره تلاش کن.'
/** The job never reached the worker queue — a broker outage, not bad content. */
const QUEUE_UNAVAILABLE_MESSAGE = 'سرویس تولید محتوا در دسترس نیست. چند لحظه دیگر دوباره تلاش کن.'

/** Persian message for a job's current status; never surfaces the raw
 * `error_code` to the learner. */
export function jobStatusMessage(
  job: Pick<GenerationJobResponse, 'status'> & { error_code?: string | null },
): string {
  if (job.status === 'failed' && job.error_code && PLANNER_OUTPUT_ERRORS.has(job.error_code)) {
    return PLANNER_OUTPUT_MESSAGE
  }
  if (job.status === 'failed' && job.error_code === 'QUEUE_UNAVAILABLE') {
    return QUEUE_UNAVAILABLE_MESSAGE
  }
  return JOB_STATUS_LABEL[job.status] ?? 'در حال پردازش…'
}

export function isJobTerminal(job: Pick<GenerationJobResponse, 'status'>): boolean {
  return job.status === 'succeeded' || job.status === 'failed'
}

// ---- diagnostic progress -------------------------------------------------------
export function diagnosticProgressLabel(current: number, total: number): string {
  return `سؤال ${toFa(current)} از ${toFa(total)}`
}

// ---- roadmap preview -----------------------------------------------------------
export const NODE_TYPE_LABEL: Record<NodeType, string> = {
  learn: 'آموزش',
  practice: 'تمرین',
  review: 'مرور',
  assessment: 'سنجش',
}

export interface RoadmapPreviewRow {
  id: string
  order: number
  title: string
  typeLabel: string
  minutesLabel: string
  prerequisiteCount: number
}

/** Nodes sorted by order, with Persian type labels and digit-formatted
 * duration — the shape `RoadmapReviewPage` renders directly. */
export function mapNodesToPreviewRows(nodes: RoadmapNodeOut[]): RoadmapPreviewRow[] {
  return [...nodes]
    .sort((a, b) => a.order - b.order)
    .map((n) => ({
      id: n.id,
      order: n.order,
      title: n.learning_objective,
      typeLabel: NODE_TYPE_LABEL[n.node_type] ?? n.node_type,
      minutesLabel: `${toFa(n.estimated_minutes)} دقیقه`,
      prerequisiteCount: n.prerequisites.length,
    }))
}

export function totalMinutesLabel(totalMinutes: number): string {
  return `${toFa(totalMinutes)} دقیقه`
}

/** The node `get_current_lesson` would pick server-side: the first
 * not-yet-completed node in order, else the last node — kept identical to
 * `backend/app/api/routes/adaptive_learning.py`'s `get_current_lesson` so the
 * client never guesses a different node than the one the API will serve. */
export function currentNode(nodes: RoadmapNodeOut[]): RoadmapNodeOut | null {
  if (nodes.length === 0) return null
  const sorted = [...nodes].sort((a, b) => a.order - b.order)
  return sorted.find((n) => n.status !== 'completed') ?? sorted[0]
}

/** Collapses the 5 backend node statuses to the 4 bookmark states — a node
 * that's merely unlocked-but-not-reached ("ready") reads the same as
 * "locked" until it becomes the active node. */
const NODE_STATUS_TO_BOOKMARK: Record<NodeStatus, LearningNodeState> = {
  locked: 'locked',
  ready: 'locked',
  in_progress: 'active',
  completed: 'complete',
  needs_review: 'review',
}

export function nodeStatusToBookmarkState(status: NodeStatus): LearningNodeState {
  return NODE_STATUS_TO_BOOKMARK[status] ?? 'locked'
}

/** Distinct book options a stranger book_id might still resolve against; used
 * to render a fallback label if a session references a book not in the
 * catalog snapshot the wizard fetched (e.g. removed after session creation). */
export function findBook(catalog: CatalogResponse, bookId: string): CatalogBook | undefined {
  return catalog.books.find((b) => b.book_id === bookId)
}

// ---- lesson stage sources ("از کجای کتاب؟") -------------------------------------
/** The source-pack entries a stage actually cites, in pack order. */
export function sourcesForStage(
  stage: Pick<LessonStageOut, 'source_chunk_ids'>,
  sourcePack: SourcePackEntry[],
): SourcePackEntry[] {
  const ids = new Set(stage.source_chunk_ids)
  return sourcePack.filter((s) => ids.has(s.chunk_id))
}

/** e.g. "ریاضی ۳ · فصل ۴ · صفحهٔ ۶۵ تا ۷۰" — omits parts the pack doesn't have. */
export function sourceCitationLabel(entry: SourcePackEntry): string {
  const parts: string[] = []
  if (entry.book) parts.push(entry.book)
  if (entry.chapter) parts.push(`فصل ${toFa(entry.chapter)}`)
  if (entry.page_start != null) {
    parts.push(
      entry.page_end != null && entry.page_end !== entry.page_start
        ? `صفحهٔ ${toFa(entry.page_start)} تا ${toFa(entry.page_end)}`
        : `صفحهٔ ${toFa(entry.page_start)}`,
    )
  }
  return parts.join(' · ') || 'منبع کتاب'
}

// ---- staged lesson: stage kind -------------------------------------------------
export const STAGE_KIND_LABEL: Record<string, string> = {
  explanation: 'توضیح',
  example: 'مثال',
  question: 'سؤال',
  remedial: 'مرور جبرانی',
  summary: 'جمع‌بندی',
}

export function stageKindLabel(kind: string): string {
  return STAGE_KIND_LABEL[kind] ?? kind
}

// ---- adaptation proposal diff ---------------------------------------------------
const OPERATION_TYPE_LABEL: Record<AdaptationOperationOut['type'], string> = {
  add_node: 'افزودن گام',
  remove_node: 'حذف گام',
  move_node: 'جابه‌جایی گام',
  change_duration: 'تغییر مدت‌زمان',
}

export interface AdaptationOperationRow {
  id: string
  typeLabel: string
  title: string
  reason: string
  deltaLabel: string
}

/** One row per operation: a Persian type/title/reason and a signed,
 * digit-formatted time delta (e.g. "+۱۵ دقیقه" / "−۱۰ دقیقه"). */
export function mapOperationsToRows(operations: AdaptationOperationOut[]): AdaptationOperationRow[] {
  return operations.map((op) => {
    const title =
      op.type === 'add_node'
        ? String((op.node?.learning_objective as string | undefined) ?? 'گام جدید')
        : op.node_id ?? ''
    const sign = op.time_delta_minutes > 0 ? '+' : op.time_delta_minutes < 0 ? '−' : ''
    return {
      id: op.id,
      typeLabel: OPERATION_TYPE_LABEL[op.type] ?? op.type,
      title,
      reason: op.reason,
      deltaLabel: `${sign}${toFa(Math.abs(op.time_delta_minutes))} دقیقه`,
    }
  })
}

// ---- session -> roadmap-library card --------------------------------------------
export type SessionCardStatus = 'generating' | 'ready_to_start' | 'failed' | 'active' | 'done'

export interface SessionCardData {
  id: string
  title: string
  statusLabel: string
  cardStatus: SessionCardStatus
  /** Where tapping the card should navigate — the review page while there's
   * no active roadmap yet, else the learning session itself. */
  href: string
}

const SESSION_STATUS_LABEL: Record<SessionCardStatus, string> = {
  generating: 'در حال ساخته شدن…',
  ready_to_start: 'آماده است، شروعش کن',
  failed: 'ساخت با خطا مواجه شد',
  active: 'در حال یادگیری',
  done: 'تکمیل‌شده',
}

const SESSION_STATUS_TO_CARD: Partial<Record<SessionStatus, SessionCardStatus>> = {
  roadmap_generating: 'generating',
  roadmap_review: 'ready_to_start',
  action_required: 'failed',
  active: 'active',
  assessment: 'active',
  adaptation_review: 'active',
  completed: 'done',
}

/** `draft`/`diagnostic` sessions have no roadmap request behind them yet — the
 * user is still mid-wizard on `/app/learn/new`, so they're left off the
 * library rather than shown as an empty card. */
export function sessionsToLibraryCards(sessions: SessionResponse[]): SessionCardData[] {
  return sessions.flatMap((s) => {
    const cardStatus = SESSION_STATUS_TO_CARD[s.status]
    if (!cardStatus) return []
    const href = cardStatus === 'generating' || cardStatus === 'ready_to_start' || cardStatus === 'failed'
      ? `/app/learn/${s.id}/roadmap-review`
      : `/app/learn/${s.id}`
    return [{ id: s.id, title: s.topic_id, statusLabel: SESSION_STATUS_LABEL[cardStatus], cardStatus, href }]
  })
}

/** Total roadmap minutes after applying only the selected operations. */
export function totalMinutesAfterSelection(
  baseMinutes: number,
  operations: AdaptationOperationOut[],
  selectedIds: Set<string>,
): number {
  return operations.reduce(
    (sum, op) => (selectedIds.has(op.id) ? sum + op.time_delta_minutes : sum),
    baseMinutes,
  )
}
