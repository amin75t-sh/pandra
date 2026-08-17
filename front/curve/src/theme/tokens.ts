/**
 * Ham-Zajr design tokens.
 *
 * Every colour here is a CSS `var()` reference, not a literal. That is what
 * makes the app themeable without touching its ~500 call sites: the same
 * `tokens.accent` resolves to green under the light scheme and orange under the
 * dark one, because the variable behind it is redefined at the `:root` level
 * (see ThemeVars.tsx). Values come from schemes.ts, which is the single source
 * of truth for both schemes.
 *
 * Consequence worth knowing: these strings are only meaningful inside CSS. Do
 * not compare them, slice them, or hand them to a canvas/2D context — read the
 * resolved colour from schemes.ts (`value(role, scheme)`) if you need a real
 * hex. Interpolating them into gradients and shadows is fine; CSS resolves the
 * variable in place.
 *
 * The dimension scales are plain numbers, taken from the Figma "Numbers" board.
 * Stay on them — that board is the reason 17px and 1.8px stroke widths are gone.
 */
import { cssVar } from './schemes'
import type { Role } from './schemes'

const v = (role: Role): string => `var(${cssVar(role)})`

export const tokens = {
  // ── Grounds and surfaces ────────────────────────────────────────────────
  bg: v('bg'),
  surface: v('surface'),
  surfaceRaised: v('surfaceRaised'),
  surfaceSunk: v('surfaceSunk'),

  // ── Text ────────────────────────────────────────────────────────────────
  fg: v('fg'),
  muted: v('muted'),
  faint: v('faint'),

  // ── Inverted surface (toast and anything else that contrasts the page) ───
  surfaceInverse: v('surfaceInverse'),
  onSurfaceInverse: v('onSurfaceInverse'),
  inverseScrim: v('inverseScrim'),
  inverseScrimHover: v('inverseScrimHover'),

  // ── Lines ───────────────────────────────────────────────────────────────
  border: v('border'),
  borderStrong: v('borderStrong'),

  // ── Accent ──────────────────────────────────────────────────────────────
  accent: v('accent'),
  accentStrong: v('accentStrong'),
  accentMuted: v('accentMuted'),
  accentSoft: v('accentSoft'),
  accentPale: v('accentPale'),
  /** Label colour for text sitting on an `accentStrong` fill. */
  accentOn: v('accentOn'),

  // ── Status ──────────────────────────────────────────────────────────────
  error: v('error'),
  errorLight: v('errorLight'),
  errorSoft: v('errorSoft'),
  errorPale: v('errorPale'),
  errorBorder: v('errorBorder'),

  warning: v('warning'),
  warningLight: v('warningLight'),
  warningSoft: v('warningSoft'),
  warningPale: v('warningPale'),
  warningBorder: v('warningBorder'),
  warningText: v('warningText'),

  success: v('success'),
  successLight: v('successLight'),
  successSoft: v('successSoft'),

  // ── Raw ramp ────────────────────────────────────────────────────────────
  primary1: v('primary1'),
  primary2: v('primary2'),
  primary3: v('primary3'),
  primary4: v('primary4'),
  primaryLow: v('primaryLow'),

  neutral1: v('neutral1'),
  neutral2: v('neutral2'),
  neutral3: v('neutral3'),
  neutral4: v('neutral4'),
  neutral5: v('neutral5'),
  neutral6: v('neutral6'),
  neutral7: v('neutral7'),
  neutral8: v('neutral8'),
  neutralLow: v('neutralLow'),

  // ── Learning-node states ────────────────────────────────────────────────
  learningComplete: v('learningComplete'),
  learningCompleteSoft: v('learningCompleteSoft'),
  learningActive: v('learningActive'),
  learningActiveSoft: v('learningActiveSoft'),
  learningReview: v('learningReview'),
  learningReviewSoft: v('learningReviewSoft'),
  learningLocked: v('learningLocked'),
  learningLockedSoft: v('learningLockedSoft'),

  // ── Deprecated hue aliases ──────────────────────────────────────────────
  // These name a colour rather than a job, so they cannot describe both schemes
  // ("teal" is orange in dark mode). They stay only so the existing call sites
  // keep compiling; point new code at the role above each one.
  /** @deprecated use `accent` */
  teal: v('accent'),
  /** @deprecated use `accentStrong` */
  tealDark: v('accentStrong'),
  /** @deprecated use `accentSoft` */
  aquaSoft: v('accentSoft'),
  /** @deprecated use `accentPale` */
  aquaPale: v('accentPale'),
  /** @deprecated use `accentMuted` */
  navySoft: v('accentMuted'),
  /** @deprecated use `warning` */
  amber: v('warning'),
  /** @deprecated use `warningSoft` */
  amberSoft: v('warningSoft'),
  /** @deprecated use `warningPale` */
  amberPale: v('warningPale'),
  /** @deprecated use `warningBorder` */
  amberBorder: v('warningBorder'),
  /** @deprecated use `warningText` */
  amberText: v('warningText'),
  /** @deprecated use `errorLight` */
  coral: v('errorLight'),
  /** @deprecated use `errorSoft` */
  coralSoft: v('errorSoft'),
  /** @deprecated use `errorPale` */
  coralPale: v('errorPale'),
  /** @deprecated use `errorBorder` */
  coralBorder: v('errorBorder'),
  /** @deprecated use `errorPale` */
  dangerSoft: v('errorPale'),
  /** @deprecated use `error` */
  error1: v('error'),
  /** @deprecated use `errorLight` */
  error2: v('errorLight'),
  /** @deprecated use `errorSoft` */
  errorLow: v('errorSoft'),
  /** @deprecated use `warning` */
  warning1: v('warning'),
  /** @deprecated use `warningLight` */
  warning2: v('warningLight'),
  /** @deprecated use `warningSoft` */
  warningLow: v('warningSoft'),
  /** @deprecated use `success` */
  success1: v('success'),
  /** @deprecated use `successLight` */
  success2: v('successLight'),
  /** @deprecated use `successSoft` */
  successLow: v('successSoft'),

  // ── Dimensions — Figma "Numbers" board ──────────────────────────────────
  // Border radius: BR/sm 8, md 12, lg 16, xl 20. The old values (12/18/24) put
  // two of three steps off this scale; `radius` and `radiusLg` now snap onto it.
  radiusXs: 8,
  radiusSm: 12,
  radius: 16,
  radiusLg: 20,

  /** Minimum tap target (icon buttons, nav items). Not a Figma value. */
  tap: 48,
} as const

export type Token = keyof typeof tokens

/**
 * Spacing scale — Figma "Numbers": 4 · 8 · 12 · 16 · 20 · 24 · 32 · 40 · 56 ·
 * 64 · 72 · 80. Written as px strings because that is what MUI's `sx` wants.
 * Anything not on this list (the old 5, 6, 9, 13, 14…) is off-grid.
 */
export const space = {
  1: '4px',
  2: '8px',
  3: '12px',
  4: '16px',
  5: '20px',
  6: '24px',
  8: '32px',
  10: '40px',
  14: '56px',
  16: '64px',
  18: '72px',
  20: '80px',
} as const

/** Stroke widths — Figma "Numbers": STR/Xsm .5, sm 1, md 1.5, lg 2, Xlg 3. */
export const stroke = {
  xs: 0.5,
  sm: 1,
  md: 1.5,
  lg: 2,
  xl: 3,
} as const

/** Icon sizes — Figma "Numbers": Icon/Xsm 16, sm 20, md 24, lg 32, Xlg 40. */
export const iconSize = {
  xs: 16,
  sm: 20,
  md: 24,
  lg: 32,
  xl: 40,
} as const

/** Border radii by Figma name, for code that reads better with the scale name. */
export const radii = {
  sm: 8,
  md: 12,
  lg: 16,
  xl: 20,
} as const
