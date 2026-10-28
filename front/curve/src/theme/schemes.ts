/** Light-only Ham-Zajr colour roles, sourced from the Figma light palette. */
export const ROLES = {
  // ── Grounds and surfaces ────────────────────────────────────────────────
  bg: '#F9F9F9',
  surface: '#FFFFFF',
  surfaceRaised: '#FEFEFE',
  surfaceSunk: '#F1F1F1',

  accentPale: '#eef4f2',
  accentSoft: '#dce8e4',

  // ── Text ────────────────────────────────────────────────────────────────
  fg: '#232B2A',
  muted: '#3F4242',
  faint: '#808080',

  // ── Inverted surface ────────────────────────────────────────────────────
  surfaceInverse: '#232B2A',
  onSurfaceInverse: '#F9F9F9',
  inverseScrim: 'rgba(255, 255, 255, 0.16)',
  inverseScrimHover: 'rgba(255, 255, 255, 0.26)',

  // ── Lines ───────────────────────────────────────────────────────────────
  border: 'rgba(77, 134, 120, 0.18)',
  borderStrong: '#D9D9D9',

  // ── Accent ──────────────────────────────────────────────────────────────
  accent: '#4D8678',
  accentStrong: '#143A34',
  accentMuted: '#306056',
  accentOn: '#FFFFFF',

  // ── Status ──────────────────────────────────────────────────────────────
  error: '#930404', // FIGMA (Lm/Error 1) / FIGMA (Error/2)
  errorLight: '#D75B5B', // FIGMA (Lm/Error 2) / FIGMA (color/red/42)
  errorSoft: 'rgba(215, 91, 91, 0.14)', // FIGMA-derived / DERIVED
  errorPale: 'rgba(215, 91, 91, 0.08)', // FIGMA-derived / DERIVED
  errorBorder: 'rgba(215, 91, 91, 0.34)', // FIGMA-derived / DERIVED

  warning: '#DBB105', // FIGMA (Lm/Warning 1) / FIGMA (color/orange/67 "Rajah")
  warningLight: '#EBCD4E', // FIGMA (Lm/Warning 2) / DERIVED
  warningSoft: 'rgba(219, 177, 5, 0.14)', // FIGMA-derived / DERIVED
  warningPale: 'rgba(219, 177, 5, 0.08)', // FIGMA-derived / DERIVED
  warningBorder: 'rgba(219, 177, 5, 0.32)', // FIGMA-derived / DERIVED
  // Readable gold for text sitting on warningSoft/warningPale.
  warningText: '#635002', // DERIVED / FIGMA (color/orange/67)
  // Neutral information (the final exam's «write on paper» tips).
  info: '#2D5B8A',
  infoPale: '#EEF4FB',
  infoText: '#1C3D5E',

  success: '#31B13A',
  successLight: '#5ED562',
  successSoft: 'rgba(49, 177, 58, 0.3)',

  // ── Raw ramp, kept addressable ──────────────────────────────────────────
  primary1: '#143A34',
  primary2: '#4D8678',
  primary3: '#72A194',
  primary4: '#A8CDC3',
  primaryLow: 'rgba(114, 161, 148, 0.4)',

  neutral1: '#FEFEFE', // FIGMA / FIGMA (inverted: 1 is the extreme)
  neutral2: '#F9F9F9', // FIGMA / DERIVED
  neutral3: '#F1F1F1', // FIGMA / FIGMA (orange/5)
  neutral4: '#D9D9D9', // FIGMA / FIGMA (-Darkmode/Bg)
  neutral5: '#B2B2B2', // FIGMA / DERIVED
  neutral6: '#808080', // FIGMA / FIGMA (Nutral/3)
  neutral7: '#3F4242', // FIGMA / FIGMA (color/grey/85)
  neutral8: '#232B2A', // FIGMA / FIGMA (Nutral/6)
  neutralLow: 'rgba(35, 43, 42, 0.8)', // FIGMA / DERIVED

  // ── Learning-node states ────────────────────────────────────────────────
  // Roadmap steps and staged lesson bookmarks.
  learningComplete: '#4D8678', // FIGMA-derived / DERIVED
  learningCompleteSoft: 'rgba(77, 134, 120, 0.14)',
  learningActive: '#DBB105', // FIGMA-derived / DERIVED
  learningActiveSoft: 'rgba(219, 177, 5, 0.14)',
  learningReview: '#D75B5B', // FIGMA-derived / DERIVED
  learningReviewSoft: 'rgba(215, 91, 91, 0.14)',
  learningLocked: '#B2B2B2', // FIGMA-derived / DERIVED
  learningLockedSoft: 'rgba(178, 178, 178, 0.16)',
} as const

export type Role = keyof typeof ROLES

/** CSS custom-property name for a role. Kept in one place so it can't drift. */
export const cssVar = (role: Role): string => `--ta-${role}`

/** Flat `{ '--ta-bg': '#F9F9F9', … }` used to emit the root variables. */
export function schemeVars(): Record<string, string> {
  return Object.fromEntries(
    (Object.keys(ROLES) as Role[]).map((role) => [cssVar(role), ROLES[role]]),
  )
}

/** Resolved hex/rgba for one role — for MUI's palette, which needs real colours. */
export function value(role: Role): string {
  return ROLES[role]
}
