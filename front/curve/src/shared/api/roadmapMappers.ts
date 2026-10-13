/**
 * Pure mappers from the backend Roadmap/Lesson contract to the existing UI
 * component shapes (RoadmapCard's `Roadmap`, RoadmapDetail's `RoadStep`). Kept
 * side-effect free so they can be checked deterministically (see
 * `scripts/api-mapping-check.mjs`) without a browser.
 */
import { toFa } from '../../utils/faDigits.ts'
import type { Roadmap as RoadmapCardData, RoadStep as RoadStepData, StepState } from '../types/roadmap'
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

/** A backend list item -> the library card shape. Progress is the share of
 * finished steps; a roadmap is done once every step is (all roadmaps are
 * AI-generated from a request, hence `fromChat`). */
export function mapListItemToCard(item: RoadmapListItem): RoadmapCardData {
  const total = item.node_count ?? 0
  const done = item.completed_count ?? 0
  const parts = [item.selected_book, LEVEL_LABEL[item.level] ?? item.level].filter(
    (p): p is string => Boolean(p),
  )
  return {
    id: item.roadmap_id,
    title: item.roadmap_title?.trim() || item.user_request,
    source: parts.join('، ') || 'نقشهٔ راه یادگیری',
    progress: total > 0 ? Math.round((done / total) * 100) : 0,
    state: total > 0 && done >= total ? 'done' : 'active',
    fromChat: true,
  }
}

/** Index of the step to work on now: the first one not completed, or -1 when
 * every step is done. */
export function currentStepIndex(nodes: RoadmapNode[]): number {
  return nodes.findIndex((n) => !n.completed)
}

/** The whole roadmap as a staircase: completed steps are done, the first
 * unfinished one is active, and everything after it stays locked — except a
 * step whose lesson was already opened, which stays open. */
export function mapNodesToSteps(nodes: RoadmapNode[]): RoadStepData[] {
  const current = currentStepIndex(nodes)
  return nodes.map((node, i) =>
    mapNodeToStep(node, node.completed ? 'done'
      : i === current ? 'active'
      : node.has_lesson ? 'open' : 'locked'))
}

/** A backend node -> a journey step. Pending (un-hydrated) nodes get a "tap to
 * open" hint as their meta; opening the step hydrates + generates the lesson. */
export function mapNodeToStep(node: RoadmapNode, state: StepState): RoadStepData {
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
    state,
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

/** The node a student should open next: the first step not completed yet.
 * Null when the roadmap has no nodes or every step is done. */
export function firstOpenNode(nodes: RoadmapNode[]): RoadmapNode | null {
  return nodes[currentStepIndex(nodes)] ?? null
}

/** Honest home progress line derived from real roadmap counts. */
export function homeProgressSummary(count: number, steps: number): string {
  return `${toFa(count)} نقشهٔ فعال، ${toFa(steps)} مرحله`
}
