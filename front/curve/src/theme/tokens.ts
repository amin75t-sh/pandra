/**
 * Calm Teal design tokens — the extras that don't map 1:1 onto MUI's palette.
 * Mirrors `desin/app-ta/styles.css :root`. Import these whenever a component
 * needs an exact surface tone or radius the palette doesn't express.
 */
export const tokens = {
  // ── 70/20/10 palette ──────────────────────────────────────────────────────
  // 70% Teal (brand/primary) · 20% Amber (secondary) · 10% Coral (accent).
  // Teal stays the dominant surface/identity colour; amber warms up rewards,
  // energy and progress; coral is the sparing attention/alert accent.
  teal: '#0f766e',
  tealDark: '#0b5f59',
  amber: '#f59e0b', // 20% — XP, streaks, highlights
  amberSoft: 'rgba(245, 158, 11, 0.14)',
  amberPale: 'rgba(245, 158, 11, 0.08)',
  amberBorder: 'rgba(245, 158, 11, 0.32)',
  coral: '#fb7185', // 10% — alerts, "today", live attention
  coralSoft: 'rgba(251, 113, 133, 0.14)',
  coralPale: 'rgba(251, 113, 133, 0.08)',
  coralBorder: 'rgba(251, 113, 133, 0.34)',

  // Surfaces beyond MUI's background.*
  aquaSoft: '#ddf7f2',
  aquaPale: '#ecfaf7',
  navySoft: '#315a57',
  dangerSoft: '#fef2f2',
  bg: '#f8fafa',
  fg: '#102a2a',
  muted: '#52706c',
  border: 'rgba(15, 118, 110, 0.16)',

  // Semantic learning-node states (staged lesson bookmark + roadmap steps).
  // Derived from the existing 70/20/10 teal/amber/coral palette — no new hues.
  learningComplete: '#0f766e',
  learningCompleteSoft: 'rgba(15, 118, 110, 0.14)',
  learningActive: '#f59e0b',
  learningActiveSoft: 'rgba(245, 158, 11, 0.14)',
  learningReview: '#fb7185',
  learningReviewSoft: 'rgba(251, 113, 133, 0.14)',
  learningLocked: '#94a3a0',
  learningLockedSoft: 'rgba(148, 163, 160, 0.16)',

  // Radii — mobile, generous but not pill-shaped everywhere.
  radiusSm: 12,
  radius: 18,
  radiusLg: 24,

  // Minimum tap target (icon buttons, nav items).
  tap: 48,
} as const

export type Token = keyof typeof tokens
