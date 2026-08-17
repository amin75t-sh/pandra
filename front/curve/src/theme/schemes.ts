/**
 * The two Ham-Zajr colour schemes, as the single source of truth.
 *
 * Light is the deep-green system; dark is the blaze-orange system. Both come
 * from the Ham-Zajr Figma file, which holds them as two separate token sets —
 * so this file is where they are reconciled into one role vocabulary.
 *
 * Each entry is `[light, dark]`. Every value is tagged:
 *
 *   FIGMA    — read straight from a Figma variable, do not "improve" it.
 *   DERIVED  — no Figma variable exists; inferred from the anchors that do.
 *              These need a designer's sign-off, and are the only values here
 *              anyone should feel free to overwrite.
 *
 * Why DERIVED exists at all: the Figma palette board specifies Light Mode in
 * full (23 values) but prints "Dark Mode" as a heading with nothing under it.
 * The dark screens then use a handful of ad-hoc variables — an orange ramp, two
 * grounds, a few greys — and no neutral/error/warning ramps whatsoever. Rather
 * than block, the gaps are filled from the anchors and flagged.
 *
 * Roles, not hues. `accent` is orange in dark mode, so a name like `teal` could
 * not survive here; the old hue names live on in tokens.ts as deprecated
 * aliases pointing at these roles.
 */

/** `[light, dark]` for every themed colour in the app. */
export const ROLES = {
  // ── Grounds and surfaces ────────────────────────────────────────────────
  // Light: Lm/Nutral 2 and pure white. Dark: Bg/1 is the page, and the cards
  // read as the warm near-black orange/5 rather than a neutral grey.
  bg: ['#F9F9F9', '#010508'], // FIGMA / FIGMA (Bg/1)
  surface: ['#FFFFFF', '#1A0A00'], // FIGMA / FIGMA (color/orange/5 "Nero")
  surfaceRaised: ['#FEFEFE', '#222222'], // FIGMA (Lm/Nutral 1) / FIGMA (-Darkmode/Bg)
  surfaceSunk: ['#F1F1F1', '#0D0603'], // FIGMA (Lm/Nutral 3) / DERIVED

  // Tinted panels. Light leans on the green mist; dark uses the Figma orange
  // alpha stops, which is exactly what the designed cards do.
  accentPale: ['#eef4f2', 'rgba(255, 98, 0, 0.08)'], // DERIVED / FIGMA (orange/50 8%)
  accentSoft: ['#dce8e4', 'rgba(255, 98, 0, 0.15)'], // DERIVED / FIGMA (orange/50 15%)

  // ── Text ────────────────────────────────────────────────────────────────
  fg: ['#232B2A', '#F3F3F3'], // FIGMA (Lm/Nutral 8) / FIGMA (Nutral/6)
  // Dark secondary text is deliberately NOT Figma's Nutral/3 (#6C6C6C) — on the
  // #010508 ground that lands near 3:1 and fails body-text contrast. Stepped up
  // to the pack's own grey/85 instead.
  muted: ['#3F4242', '#D9D9D9'], // FIGMA (Lm/Nutral 7) / DERIVED
  faint: ['#808080', '#9A9A9A'], // FIGMA (Lm/Nutral 6) / DERIVED

  // ── Inverted surface ────────────────────────────────────────────────────
  // For elements that deliberately contrast with the page rather than sit on it
  // — the toast is the only one today. These have to flip with the scheme: a
  // toast painted `fg` goes light on a dark page, so its label cannot be white.
  surfaceInverse: ['#232B2A', '#F3F3F3'], // FIGMA (Lm/Nutral 8) / FIGMA (Nutral/6)
  onSurfaceInverse: ['#F9F9F9', '#010508'], // FIGMA / FIGMA (Bg/1)
  inverseScrim: ['rgba(255, 255, 255, 0.16)', 'rgba(1, 5, 8, 0.12)'], // DERIVED
  inverseScrimHover: ['rgba(255, 255, 255, 0.26)', 'rgba(1, 5, 8, 0.22)'], // DERIVED

  // ── Lines ───────────────────────────────────────────────────────────────
  border: ['rgba(77, 134, 120, 0.18)', 'rgba(243, 243, 243, 0.14)'], // FIGMA-derived / DERIVED
  borderStrong: ['#D9D9D9', 'rgba(243, 243, 243, 0.26)'], // FIGMA (Lm/Nutral 4) / DERIVED

  // ── Accent ──────────────────────────────────────────────────────────────
  // In light, the darker green carries filled surfaces and the mid green is the
  // everyday accent. On a near-black ground that inverts: the vivid orange is
  // the fill, and the lighter orange is what stays legible as text and icons.
  accent: ['#4D8678', '#FFA04D'], // FIGMA (Lm/Primery 2) / FIGMA (color/orange/65)
  accentStrong: ['#143A34', '#FF6200'], // FIGMA (Lm/Primery 1) / FIGMA (color/orange/50 "Blaze Orange")
  accentMuted: ['#306056', '#C24A00'], // DERIVED / DERIVED
  // Figma sets white label text on the orange fills. Kept to match the design,
  // though #FFFFFF on #FF6200 is ~2.9:1 — see the note in docs/adr/0001.
  accentOn: ['#FFFFFF', '#FFFFFF'], // FIGMA / FIGMA

  // ── Status ──────────────────────────────────────────────────────────────
  error: ['#930404', '#FF2727'], // FIGMA (Lm/Error 1) / FIGMA (Error/2)
  errorLight: ['#D75B5B', '#C01616'], // FIGMA (Lm/Error 2) / FIGMA (color/red/42)
  errorSoft: ['rgba(215, 91, 91, 0.14)', 'rgba(255, 39, 39, 0.16)'], // FIGMA-derived / DERIVED
  errorPale: ['rgba(215, 91, 91, 0.08)', 'rgba(255, 39, 39, 0.09)'], // FIGMA-derived / DERIVED
  errorBorder: ['rgba(215, 91, 91, 0.34)', 'rgba(255, 39, 39, 0.38)'], // FIGMA-derived / DERIVED

  warning: ['#DBB105', '#F3BA63'], // FIGMA (Lm/Warning 1) / FIGMA (color/orange/67 "Rajah")
  warningLight: ['#EBCD4E', '#FFD08A'], // FIGMA (Lm/Warning 2) / DERIVED
  warningSoft: ['rgba(219, 177, 5, 0.14)', 'rgba(243, 186, 99, 0.16)'], // FIGMA-derived / DERIVED
  warningPale: ['rgba(219, 177, 5, 0.08)', 'rgba(243, 186, 99, 0.09)'], // FIGMA-derived / DERIVED
  warningBorder: ['rgba(219, 177, 5, 0.32)', 'rgba(243, 186, 99, 0.36)'], // FIGMA-derived / DERIVED
  // Readable gold for text sitting on warningSoft/warningPale.
  warningText: ['#635002', '#F3BA63'], // DERIVED / FIGMA (color/orange/67)

  // Dark success is Figma's own spring green — the colour the designed
  // "تایید شده" badge uses.
  success: ['#31B13A', '#2BD4A8'], // FIGMA (Lm/Success 1) / FIGMA (color/spring green/50)
  successLight: ['#5ED562', '#5FE3C0'], // FIGMA (Lm/Success 2) / DERIVED
  successSoft: ['rgba(49, 177, 58, 0.3)', 'rgba(43, 212, 168, 0.18)'], // FIGMA / DERIVED

  // ── Raw ramp, kept addressable ──────────────────────────────────────────
  // Components reference these directly in places; they flip with the scheme
  // like everything else, so a "primary1" in dark mode is the orange anchor.
  primary1: ['#143A34', '#FF6200'], // FIGMA / FIGMA
  primary2: ['#4D8678', '#FFA04D'], // FIGMA / FIGMA
  primary3: ['#72A194', '#F3BA63'], // FIGMA / FIGMA (orange/67)
  primary4: ['#A8CDC3', '#FFD08A'], // FIGMA / DERIVED
  primaryLow: ['rgba(114, 161, 148, 0.4)', 'rgba(255, 160, 77, 0.28)'], // FIGMA / DERIVED

  neutral1: ['#FEFEFE', '#010508'], // FIGMA / FIGMA (inverted: 1 is the extreme)
  neutral2: ['#F9F9F9', '#0D0603'], // FIGMA / DERIVED
  neutral3: ['#F1F1F1', '#1A0A00'], // FIGMA / FIGMA (orange/5)
  neutral4: ['#D9D9D9', '#222222'], // FIGMA / FIGMA (-Darkmode/Bg)
  neutral5: ['#B2B2B2', '#3A3A3A'], // FIGMA / DERIVED
  neutral6: ['#808080', '#6C6C6C'], // FIGMA / FIGMA (Nutral/3)
  neutral7: ['#3F4242', '#D9D9D9'], // FIGMA / FIGMA (color/grey/85)
  neutral8: ['#232B2A', '#F3F3F3'], // FIGMA / FIGMA (Nutral/6)
  neutralLow: ['rgba(35, 43, 42, 0.8)', 'rgba(243, 243, 243, 0.8)'], // FIGMA / DERIVED

  // ── Learning-node states ────────────────────────────────────────────────
  // Roadmap steps and staged lesson bookmarks. Derived from the ramp above in
  // both schemes — no new hues in either.
  learningComplete: ['#4D8678', '#2BD4A8'], // FIGMA-derived / DERIVED
  learningCompleteSoft: ['rgba(77, 134, 120, 0.14)', 'rgba(43, 212, 168, 0.16)'],
  learningActive: ['#DBB105', '#FF6200'], // FIGMA-derived / DERIVED
  learningActiveSoft: ['rgba(219, 177, 5, 0.14)', 'rgba(255, 98, 0, 0.18)'],
  learningReview: ['#D75B5B', '#FF2727'], // FIGMA-derived / DERIVED
  learningReviewSoft: ['rgba(215, 91, 91, 0.14)', 'rgba(255, 39, 39, 0.16)'],
  learningLocked: ['#B2B2B2', '#6C6C6C'], // FIGMA-derived / DERIVED
  learningLockedSoft: ['rgba(178, 178, 178, 0.16)', 'rgba(108, 108, 108, 0.22)'],
} as const

export type Role = keyof typeof ROLES

/** CSS custom-property name for a role. Kept in one place so it can't drift. */
export const cssVar = (role: Role): string => `--ta-${role}`

/** `light` is index 0 and `dark` is index 1 throughout. */
export const SCHEME_INDEX = { light: 0, dark: 1 } as const
export type SchemeName = keyof typeof SCHEME_INDEX

/** Flat `{ '--ta-bg': '#F9F9F9', … }` for one scheme, used to emit the vars. */
export function schemeVars(scheme: SchemeName): Record<string, string> {
  const i = SCHEME_INDEX[scheme]
  return Object.fromEntries(
    (Object.keys(ROLES) as Role[]).map((role) => [cssVar(role), ROLES[role][i]]),
  )
}

/** Resolved hex/rgba for one role — for MUI's palette, which needs real colours. */
export function value(role: Role, scheme: SchemeName): string {
  return ROLES[role][SCHEME_INDEX[scheme]]
}
