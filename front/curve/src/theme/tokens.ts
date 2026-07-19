/**
 * Calm Teal design tokens — the extras that don't map 1:1 onto MUI's palette.
 * Mirrors `desin/app-ta/styles.css :root`. Import these whenever a component
 * needs an exact surface tone or radius the palette doesn't express.
 */
export const tokens = {
  // Surfaces beyond MUI's background.*
  aquaSoft: '#ddf7f2',
  aquaPale: '#ecfaf7',
  navySoft: '#315a57',
  dangerSoft: '#fef2f2',
  bg: '#f4fbfa',
  fg: '#102a2a',
  muted: '#52706c',
  border: 'rgba(15, 118, 110, 0.16)',

  // Radii — mobile, generous but not pill-shaped everywhere.
  radiusSm: 12,
  radius: 18,
  radiusLg: 24,

  // Minimum tap target (icon buttons, nav items).
  tap: 48,
} as const

export type Token = keyof typeof tokens
