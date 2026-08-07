/**
 * Ham-Zajr design tokens — the extras that don't map 1:1 onto MUI's palette.
 * Values come from the Ham-Zajr Figma palette (Light Mode): Primary (deep
 * green), Secondary (navy), Neutral (8-step gray), Error/Warning/Success.
 * Import these whenever a component needs an exact surface tone or radius
 * the palette doesn't express.
 */
export const tokens = {
  // ── Ham-Zajr ramp (Light Mode) ────────────────────────────────────────────
  primary1: '#143A34',
  primary2: '#4D8678',
  primary3: '#72A194',
  primary4: '#A8CDC3',
  primaryLow: 'rgba(114, 161, 148, 0.4)',

  secondary1: '#002952',
  secondary2: '#0F4274',
  secondary3: '#3C74AA',
  secondary4: '#79A2CA',
  secondaryLow: 'rgba(15, 66, 116, 0.4)',

  neutral1: '#FEFEFE',
  neutral2: '#F9F9F9',
  neutral3: '#F1F1F1',
  neutral4: '#D9D9D9',
  neutral5: '#B2B2B2',
  neutral6: '#808080',
  neutral7: '#3F4242',
  neutral8: '#232B2A',
  neutralLow: 'rgba(35, 43, 42, 0.8)',

  error1: '#930404',
  error2: '#D75B5B',
  errorLow: 'rgba(188, 61, 61, 0.3)',

  warning1: '#DBB105',
  warning2: '#EBCD4E',
  warningLow: 'rgba(219, 177, 5, 0.3)',

  success1: '#31B13A',
  success2: '#5ED562',
  successLow: 'rgba(49, 177, 58, 0.3)',

  // ── Legacy semantic aliases ───────────────────────────────────────────────
  // Kept so existing components don't need touching; values now source from
  // the ramp above. teal/tealDark = brand green (Primary), amber = XP/reward
  // gold (Warning), coral = alert/review accent (Error).
  teal: '#4D8678',
  tealDark: '#143A34',
  amber: '#DBB105',
  amberSoft: 'rgba(219, 177, 5, 0.14)',
  amberPale: 'rgba(219, 177, 5, 0.08)',
  amberBorder: 'rgba(219, 177, 5, 0.32)',
  amberText: '#635002', // readable dark-gold for text on amberSoft/amberPale backgrounds
  coral: '#D75B5B',
  coralSoft: 'rgba(215, 91, 91, 0.14)',
  coralPale: 'rgba(215, 91, 91, 0.08)',
  coralBorder: 'rgba(215, 91, 91, 0.34)',

  // Surfaces beyond MUI's background.*
  aquaSoft: '#dce8e4',
  aquaPale: '#eef4f2',
  navySoft: '#306056',
  dangerSoft: '#fcf2f2',
  bg: '#F9F9F9',
  fg: '#232B2A',
  muted: '#3F4242',
  border: 'rgba(77, 134, 120, 0.18)',

  // Semantic learning-node states (staged lesson bookmark + roadmap steps).
  // Derived from the Ham-Zajr ramp — no new hues.
  learningComplete: '#4D8678',
  learningCompleteSoft: 'rgba(77, 134, 120, 0.14)',
  learningActive: '#DBB105',
  learningActiveSoft: 'rgba(219, 177, 5, 0.14)',
  learningReview: '#D75B5B',
  learningReviewSoft: 'rgba(215, 91, 91, 0.14)',
  learningLocked: '#B2B2B2',
  learningLockedSoft: 'rgba(178, 178, 178, 0.16)',

  // Radii — mobile, generous but not pill-shaped everywhere.
  radiusSm: 12,
  radius: 18,
  radiusLg: 24,

  // Minimum tap target (icon buttons, nav items).
  tap: 48,
} as const

export type Token = keyof typeof tokens
