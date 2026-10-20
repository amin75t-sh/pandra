interface MdNode {
  type: string
  value?: string
  children?: MdNode[]
  data?: Record<string, unknown>
}

const OPEN = /^<u\s*>$/i
const CLOSE = /^<\/u\s*>$/i
const BREAK = /^<br\s*\/?>$/i

const isHtml = (n: MdNode, re: RegExp) => n.type === 'html' && re.test((n.value ?? '').trim())

function walk(node: MdNode): void {
  if (!node.children) return
  const kids = node.children
  const next: MdNode[] = []
  for (let i = 0; i < kids.length; i++) {
    const child = kids[i]
    if (isHtml(child, OPEN)) {
      const end = kids.findIndex((k, j) => j > i && isHtml(k, CLOSE))
      if (end === -1) continue                     // an unmatched <u> is dropped, never shown as text
      const inner: MdNode = { type: 'paragraph', children: kids.slice(i + 1, end) }
      walk(inner)
      next.push({ type: 'underline', data: { hName: 'u' }, children: inner.children })
      i = end
    } else if (isHtml(child, CLOSE)) {
      continue
    } else if (isHtml(child, BREAK)) {
      next.push({ type: 'break' })
    } else {
      walk(child)
      next.push(child)
    }
  }
  node.children = next
}

/**
 * Remark plugin: the final exam OCR marks underlined words with `<u>…</u>`
 * («ترجم الکلمات التی تحتها خط») and the odd line break with `<br>`. Raw HTML
 * is not rendered, so without this the tags show up as literal text. Only these
 * two tags are mapped; any other HTML is left alone.
 */
export function remarkUnderline() {
  return (tree: MdNode) => walk(tree)
}
