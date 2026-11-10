/**
 * LaTeX commands that a JSON decoder ate.
 *
 * Models write `\frac`, `\beta`, `\times` inside JSON strings without doubling
 * the backslash, so the decoder reads `\f`, `\b`, `\t`, `\r` as control
 * characters: `\frac` arrives as form feed + «rac», which KaTeX shows as red
 * «rac». Form feed and backspace never belong in text, so they always go back
 * to `\f` / `\b`. Tab and carriage return can be real whitespace, so they are
 * restored only in front of the tail of a command they would have started
 * (`\times`, `\to`, `\theta`, `\rho`, `\right`, …).
 */
const TAB_TAILS = /\t(?=(?:imes|ext|heta|au|an|ilde|riangle|frac|op)|o(?![a-z]))/g
const CR_TAILS = /\r(?=ho|ight|angle|ceil|floor)/g

export function repairLatexEscapes(s: string): string {
  if (!/[\f\b\t\r]/.test(s)) return s
  return s
    .replace(/\f/g, '\\f')
    // oxlint-disable-next-line no-control-regex -- matching backspace is the point
    .replace(/\x08/g, '\\b')
    .replace(TAB_TAILS, '\\t')
    .replace(CR_TAILS, '\\r')
}
