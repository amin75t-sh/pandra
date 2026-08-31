/**
 * Pure mappers from the backend Roadmap/Lesson contract to the existing UI
 * component shapes (RoadmapCard's `Roadmap`, RoadmapDetail's `RoadStep`). Kept
 * side-effect free so they can be checked deterministically (see
 * `scripts/api-mapping-check.mjs`) without a browser.
 */
import { toFa } from '../../utils/faDigits.ts'
import type { Roadmap as RoadmapCardData, RoadStep as RoadStepData } from '../types/roadmap'
import type { RoadmapListItem, RoadmapNode, Lesson } from './roadmapApi'

export const LEVEL_LABEL: Record<string, string> = {
  beginner: 'مقدماتی',
  intermediate: 'متوسط',
  exam_review: 'مرور امتحان',
}

export type RoadmapRebuildAction =
  | { kind: 'redirect'; roadmapId: string }
  | { kind: 'rebuild' }
  | { kind: 'none' }

export function roadmapRebuildAction(
  roadmap: Pick<RoadmapListItem, 'needs_rebuild' | 'replacement_roadmap_id'>,
): RoadmapRebuildAction {
  if (roadmap.replacement_roadmap_id) {
    return { kind: 'redirect', roadmapId: roadmap.replacement_roadmap_id }
  }
  if (roadmap.needs_rebuild) return { kind: 'rebuild' }
  return { kind: 'none' }
}

/** A backend list item -> the library card shape. The backend has no progress
 * model yet, so progress is 0 and the state is always 'active' (all roadmaps are
 * AI-generated from a request, hence `fromChat`). */
export function mapListItemToCard(item: RoadmapListItem): RoadmapCardData {
  const parts = [item.selected_book, LEVEL_LABEL[item.level] ?? item.level].filter(
    (p): p is string => Boolean(p),
  )
  return {
    id: item.roadmap_id,
    title: item.roadmap_title?.trim() || item.user_request,
    source: parts.join(' · ') || 'نقشهٔ راه یادگیری',
    progress: 0,
    state: 'active',
    fromChat: true,
  }
}

/** A backend node -> a journey step. Pending (un-hydrated) nodes get a "tap to
 * open" hint as their meta; opening the step hydrates + generates the lesson. */
export function mapNodeToStep(node: RoadmapNode, index: number): RoadStepData {
  const meta =
    node.description?.trim() ||
    node.learning_goal?.trim() ||
    (node.detail_status === 'pending'
      ? 'برای دیدن درس این مرحله، بازش کن'
      : 'درس این مرحله آماده است')
  return {
    n: node.order,
    title: node.display_title?.trim() || node.header,
    meta,
    state: 'active',
    today: index === 0 || undefined,
  }
}

/** Persian grounding notice for a lesson, or null when fully grounded. Drives
 * the "retrieval weak / not enough context" banner on the lesson page. */
export function lessonGroundingNotice(lesson: Pick<Lesson, 'context_status' | 'grounding_status'>): string | null {
  if (lesson.grounding_status === 'not_enough_rag_context' || lesson.context_status === 'insufficient') {
    return 'برای این مرحله محتوای کافی در کتاب پیدا نشد. لطفاً بعداً دوباره تلاش کن یا مرحلهٔ دیگری را باز کن.'
  }
  if (lesson.grounding_status === 'partially_grounded' || lesson.context_status === 'partial') {
    return 'این درس تا حدی بر پایهٔ کتاب ساخته شده است؛ برای اطمینان به منابع مراجعه کن.'
  }
  return null
}

export const DIFFICULTY_LABEL: Record<'easy' | 'medium' | 'hard', string> = {
  easy: 'آسان',
  medium: 'متوسط',
  hard: 'دشوار',
}

/** The node a student should open next: the first un-hydrated (pending) node,
 * else the first node. Null when the roadmap has no nodes. */
export function firstOpenNode(nodes: RoadmapNode[]): RoadmapNode | null {
  if (nodes.length === 0) return null
  return nodes.find((n) => n.detail_status !== 'ready') ?? nodes[0]
}

/** Honest home progress line derived from real roadmap counts. */
export function homeProgressSummary(count: number, steps: number): string {
  return `${toFa(count)} نقشهٔ فعال · ${toFa(steps)} مرحله`
}
