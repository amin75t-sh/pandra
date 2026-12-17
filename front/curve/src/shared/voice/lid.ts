/**
 * Language-ID decision + transcript cleanup for the on-device voice input.
 *
 * tinylid returns a probability per language class; we only support Persian
 * and English, so probabilities are restricted to those two and anything
 * ambiguous (noise, silence, mixed speech) stays on Persian — the product's
 * default — rather than flipping the recognizer to the wrong model.
 */

export type VoiceLang = 'fa' | 'en'

/** Minimum English probability needed to switch away from Persian. */
export const EN_CONFIDENCE_MIN = 0.6

/** Select the model to run: `en` only when tinylid is confident, else `fa`. */
export function pickLanguage(labels: readonly string[], probs: ArrayLike<number>): VoiceLang {
  let fa = 0
  let en = 0
  let hasFa = false
  let hasEn = false
  for (let i = 0; i < labels.length; i++) {
    const label = labels[i].toLowerCase()
    const p = Number(probs[i] ?? 0)
    if (label === 'fa') {
      hasFa = true
      fa = p
    } else if (label === 'en') {
      hasEn = true
      en = p
    }
  }
  if (!hasEn) return 'fa'
  if (!hasFa) return 'en'
  if (en >= EN_CONFIDENCE_MIN && en > fa) return 'en'
  return 'fa'
}

/** Collapse ASR whitespace without touching Persian ZWNJ or punctuation. */
export function cleanTranscript(text: string): string {
  return text.replace(/\s+/g, ' ').trim()
}
