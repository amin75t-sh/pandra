import { toFa } from '../../utils/faDigits.ts'

/** «[منبع 1]», «[منبع ۲، ۳]», «[منبع 1, 4]» as the tutor writes them. */
const CITATION = /\[\s*منبع\s*([0-9۰-۹][0-9۰-۹،,\s]*)\]/g

/** A thin non-breaking space: keeps the marker attached to the word/phrase it
 *  belongs to, so it never wraps alone onto the start of the next line. */
export const CITATION_SPACE = '\u202F'

/** Punctuation that must sit before the marker, not after it. */
const TRAILING_PUNCT = /^[.!؟?،,؛;:…]+/

interface MdNode {
  type: string
  value?: string
  children?: MdNode[]
  data?: Record<string, unknown>
}

/** One citation as a small superscript element, digits in Persian. */
function citationNode(numbers: string): MdNode {
  const label = numbers.split(/[،,\s]+/).filter(Boolean).map(toFa).join('،')
  return {
    type: 'citation',
    // mdast-util-to-hast renders an unknown node from these fields.
    data: { hName: 'sup', hProperties: { className: ['ta-cite'] } },
    children: [{ type: 'text', value: label }],
  }
}

/** Move sentence punctuation that follows a marker onto the sentence itself.
 *  «جمله [منبع 4].» → «جمله.» + marker; «سؤال؟[منبع 4]» keeps «؟» attached.
 *  Returns the punctuation-adjusted sentence, the remaining text after the
 *  consumed punctuation, and how many characters of `after` were consumed. */
function splitPunctuation(before: string, after: string): [string, string, number] {
  const folded = before.replace(/\s+$/, '')
  const match = TRAILING_PUNCT.exec(after)
  if (!match) return [folded, after, 0]
  const consumed = match[0].length
  let moved = match[0]
  // «جمله. [منبع 4].» or «سؤال؟ [منبع 4].» — no doubled full stop.
  if (folded.endsWith('.')) moved = moved.replace(/^\.+/, '')
  if ((folded.endsWith('؟') || folded.endsWith('?')) && /^\.+$/.test(moved)) {
    moved = ''
  }
  return [folded + moved, after.slice(consumed), consumed]
}

function splitText(value: string): MdNode[] | null {
  CITATION.lastIndex = 0
  if (!CITATION.test(value)) return null
  CITATION.lastIndex = 0
  const out: MdNode[] = []
  let cursor = 0
  for (const m of value.matchAll(CITATION)) {
    const start = m.index ?? 0
    const end = start + m[0].length
    const [before, after, consumed] = splitPunctuation(
      value.slice(cursor, start), value.slice(end))
    if (before) out.push({ type: 'text', value: before })
    // Keep the marker glued to the preceding phrase; never lead the line.
    if (out.length > 0) out.push({ type: 'text', value: CITATION_SPACE })
    out.push(citationNode(m[1]))
    cursor = end + consumed
    void after
  }
  if (cursor < value.length) out.push({ type: 'text', value: value.slice(cursor) })
  return out
}

function walk(node: MdNode): void {
  if (!node.children) return
  const next: MdNode[] = []
  for (const child of node.children) {
    const parts = child.type === 'text' && child.value ? splitText(child.value) : null
    if (parts) next.push(...parts)
    else {
      walk(child)
      next.push(child)
    }
  }
  node.children = next
}

/**
 * Remark plugin: the tutor's inline source markers become small superscript
 * numbers (`<sup class="ta-cite">۱</sup>`) instead of «[منبع 1]» in the middle
 * of a sentence. Terminal punctuation is kept on the sentence, followed by a
 * thin non-breaking space and the marker, so a marker never starts a line.
 * Text inside code and math is not touched (those are not `text` nodes).
 */
export function remarkCitations() {
  return (tree: MdNode) => walk(tree)
}
