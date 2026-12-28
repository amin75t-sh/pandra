/**
 * Conservative display-time readability for tutor answers (U1).
 *
 * 1. Legacy answers stored source numbers as bold digits («نزدیکن**۴**.»).
 *    When the answer actually carries sources and the number is a valid source
 *    index (and is not a plain value like «جواب **۴** است»), it becomes a
 *    canonical `[منبع ۴]` marker that `remarkCitations` turns into a chip.
 *    Without source evidence a bold number stays ordinary bold emphasis.
 * 2. Only at clear sentence boundaries before a new example / summary /
 *    closing question does it insert a blank line, so definition, examples
 *    and the final question read as separate paragraphs. It never splits
 *    after every full stop and never touches code, math, lists, links or
 *    quotes.
 *
 * Stored message text is not modified; this runs at render time only.
 */

const PROTECTED = /(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`|\$\$[\s\S]*?\$\$|\$[^$\n]*\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\[[^\]\n]+\]\([^)\n]*\))/g

// Markdown block lines that are not ordinary prose: quotes, headings, lists.
// Multi-line poems and quotes must survive untouched.
const PROTECTED_LINE = /^[ \t]{0,3}(?:>|#{1,6}\s|[-*+]\s|\d+[.)]\s)/

const PERSIAN_DIGITS = '۰۱۲۳۴۵۶۷۸۹'

function toInt(digits: string): number {
  let out = ''
  for (const ch of digits) {
    const idx = PERSIAN_DIGITS.indexOf(ch)
    out += idx >= 0 ? String(idx) : ch
  }
  return Number(out)
}

const BOLD_NUMBER = /\*\*\s*([0-9۰-۹]+)\s*\*\*/g

// «جواب **۴** است» is an ordinary value, not a citation, even with sources.
const NOT_A_CITATION_BEFORE = new Set([
  'جواب', 'پاسخ', 'گزینه', 'عدد', 'نمره', 'امتیاز', 'درجه', 'کلاس', 'سطح', '=', '=',
])

const TRANSITION_WORDS =
  '(?:مثلاً|مثلا|برای\\s+مثال|یه\\s+نمونه(?:ٔ|‌ی)?(?:\\s+دیگه|\\s+دیگر)?|یک\\s+نمونه(?:ٔ|‌ی)?(?:\\s+دیگه|\\s+دیگر)?|نمونهٔ\\s+دیگه|نمونه‌ی\\s+دیگه|نمونه\\s+دیگه|نمونه\\s+دیگر|پس\\s+تو|پس\\s+این|پس\\s+وقتی|پس\\s+اگه|جمع‌بندی|جمع\\s+بندی|حالا\\s+بگو|حالا\\s+می‌تونی|پرسش\\s+پایانی|سؤال\\s+پایانی)'
const PARAGRAPH_BREAK = new RegExp(`([.!؟?…])[ \\t]+(?=${TRANSITION_WORDS})`, 'g')
const BLANK_LINE_SPLIT = /(\n[ \t]*\n+)/

function replaceBoldCitations(text: string, sourceCount: number): string {
  if (sourceCount < 1) return text
  return text.replace(BOLD_NUMBER, (match, digits: string, offset: number) => {
    const index = toInt(digits)
    if (!Number.isInteger(index) || index < 1 || index > sourceCount) return match
    // Legacy citation markers were glued to the phrase they cited
    // («نزدیکن**۴**»). A spaced bold value like «فصل **۴**» or «مرحلهٔ **۲**»
    // is ordinary emphasis and must stay untouched.
    const attached = offset > 0 && !/\s/.test(text[offset - 1])
    if (!attached) return match
    const before = text.slice(0, offset).replace(/\s+$/, '')
    const previousWord = before.split(/[\s\u200c]+/).pop() ?? ''
    if (NOT_A_CITATION_BEFORE.has(previousWord)) return match
    return `[منبع ${index}]`
  })
}

function breakParagraphs(text: string): string {
  return text
    .split(BLANK_LINE_SPLIT)
    .map((part, index) =>
      index % 2 === 1 ? part : part.replace(PARAGRAPH_BREAK, '$1\n\n'))
    .join('')
}

// Some textbook answers end a Persian sentence with [12][14]. Only treat
// trailing, in-range references as citations, never array indexes or math.
function replaceBracketCitations(line: string, sourceCount: number): string {
  if (!sourceCount) return line
  return line.replace(/([\p{Script=Arabic}؟.!»])\s*((?:\[[0-9۰-۹]+\])+)(?=[.؟!]|\s*$)/gu,
    (match, preceding: string, markers: string) => {
      const indexes = markers.slice(1, -1).split('][').map(toInt)
      if (indexes.some((i) => i < 1 || i > sourceCount)) return match
      return preceding + indexes.map((i) => `[منبع ${i}]`).join('')
    })
}

function transformLine(line: string, sourceCount: number): string {
  const withCitations = replaceBoldCitations(replaceBracketCitations(line, sourceCount), sourceCount)
  return breakParagraphs(withCitations).replace(/&#x20;/g, ' ')
}

function transformPlain(plain: string, sourceCount: number): string {
  return plain
    .split('\n')
    .map((line) => (PROTECTED_LINE.test(line) ? line : transformLine(line, sourceCount)))
    .join('\n')
}

/** Prepare a tutor answer for rendering. Protected segments (code, math)
 *  pass through unchanged. */
export function prepareTutorAnswer(text: string, sourceCount = 0): string {
  if (!text) return text
  let out = ''
  let last = 0
  PROTECTED.lastIndex = 0
  for (const m of text.matchAll(PROTECTED)) {
    const start = m.index ?? 0
    out += transformPlain(text.slice(last, start), sourceCount)
    out += m[0]
    last = start + m[0].length
  }
  out += transformPlain(text.slice(last), sourceCount)
  return out
}
