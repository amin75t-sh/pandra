/**
 * Shared shape for a roadmap card/step across the roadmap library, detail, and
 * home-teaser UI. Real data is mapped onto these from the backend contract in
 * `shared/api/roadmapMappers.ts` — this file holds only the shape, no data.
 */

// ── Roadmaps (library + detail share this shape) ────────────────────────────
export type RoadmapState = 'active' | 'done'

export interface Roadmap {
  id: string
  title: string
  source: string
  /** 0–100 completion. */
  progress: number
  state: RoadmapState
  /** "از گفتگو" origin chip. */
  fromChat: boolean
  today?: boolean
  fresh?: boolean
}

// ── Roadmap detail ──────────────────────────────────────────────────────────
/** A roadmap is a staircase: `done` steps, then the one `active` step (the
 * first unfinished one), then `locked` steps until the one before is done.
 * A later step that already has a lesson is `open`: reachable, not current. */
export type StepState = 'done' | 'active' | 'open' | 'locked'

export interface RoadStep {
  n: number
  title: string
  meta: string
  state: StepState
  progress?: number
  time?: string
  xp?: number
  today?: boolean
  reward?: boolean
}
