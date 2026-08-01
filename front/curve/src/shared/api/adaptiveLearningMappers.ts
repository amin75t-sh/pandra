/**
 * Pure mappers from the AdaptiveLearning backend contract to UI-ready shapes.
 * Side-effect free so they can be checked deterministically (see
 * `scripts/api-mapping-check.ts`) without a browser.
 */
import { toFa } from '../../utils/faDigits.ts'
import type {
  CatalogBook,
  CatalogResponse,
  GenerationJobResponse,
  JobStatus,
  NodeType,
  RoadmapNodeOut,
} from '../types/adaptiveLearning'

// ---- catalog -> wizard options ------------------------------------------------
export interface BookOption {
  value: string
  label: string
}

/** Books collapsed to `{value, label}` select options, e.g. "ریاضی ۳ (دوازدهم)". */
export function mapCatalogToBookOptions(catalog: CatalogResponse): BookOption[] {
  return catalog.books.map((b) => ({ value: b.book_id, label: `${b.book} (${b.grade_label})` }))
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

/** Persian message for a job's current status; never surfaces the raw
 * `error_code` to the learner. */
export function jobStatusMessage(job: Pick<GenerationJobResponse, 'status'>): string {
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

/** Distinct book options a stranger book_id might still resolve against; used
 * to render a fallback label if a session references a book not in the
 * catalog snapshot the wizard fetched (e.g. removed after session creation). */
export function findBook(catalog: CatalogResponse, bookId: string): CatalogBook | undefined {
  return catalog.books.find((b) => b.book_id === bookId)
}
