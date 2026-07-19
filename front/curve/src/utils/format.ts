import { toFa } from './faDigits'

/**
 * Persian-aware display formatters — all numeric UI in the design renders in
 * Persian digits. Built on the existing `toFa` so there is a single source
 * for digit conversion. Latin product terms ("XP", "%", ":") stay ASCII as in
 * the source.
 */

/** `340` → `"۳۴۰ XP"` — experience chip used across home, profile, roadmap. */
export const xp = (n: number): string => `${toFa(n)} XP`

/** `60` → `"۶۰٪"` — a standalone percentage (RTL percent sign). */
export const pct = (n: number): string => `${toFa(n)}٪`

/** `15` → `"+۱۵ XP"` — a gain shown in quiz/roadmap rewards. */
export const xpGain = (n: number): string => `+${toFa(n)} XP`

/** `8` → `"۰۸"` — zero-padded two-digit number (timer minutes/seconds). */
export const pad2 = (n: number): string => toFa(String(n).padStart(2, '0'))

/** `(1500, 0)` → `"25:00"` in Persian digits — mm:ss countdown. */
export const mmss = (totalSeconds: number): string => {
  const m = Math.floor(totalSeconds / 60)
  const s = totalSeconds % 60
  return `${pad2(m)}:${pad2(s)}`
}
