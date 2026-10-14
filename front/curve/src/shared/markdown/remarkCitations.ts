import { toFa } from '../../utils/faDigits.ts'

/** «[منبع 1]», «[منبع ۲، ۳]», «[منبع 1, 4]» as the tutor writes them. */
const CITATION = /\[\s*منبع\s*([0-9۰-۹][0-9۰-۹،,\s]*)\]/g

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

function splitText(value: string): MdNode[] | null {
  CITATION.lastIndex = 0
  if (!CITATION.test(value)) return null
  CITATION.lastIndex = 0
  const out: MdNode[] = []
  let last = 0
  for (const m of value.matchAll(CITATION)) {
    const start = m.index ?? 0
    // The space before a citation belongs to the marker, not the sentence.
    const before = value.slice(last, start).replace(/\s+$/, '')
    if (before) out.push({ type: 'text', value: before })
    out.push(citationNode(m[1]))
    last = start + m[0].length
  }
  if (last < value.length) out.push({ type: 'text', value: value.slice(last) })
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
 * of a sentence. Text inside code and math is not touched (those are not
 * `text` nodes).
 */
export function remarkCitations() {
  return (tree: MdNode) => walk(tree)
}
