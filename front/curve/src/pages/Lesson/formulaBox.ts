/**
 * The lesson's «فرمول کلیدی» box, from whatever shape the model gave it.
 *
 * Seen in production: `{text}` (Persian prose with inline `$…$`), `{formula,
 * defining_variables:[{symbol, meaning}]}` (bare LaTeX, no `$`), and
 * `{formulas:[…]}` (a list). Each field becomes one renderable item that
 * knows its own direction: Persian text is RTL even when its first strong
 * letter is a Latin symbol (`1) $A = Z + N$ (A: عدد جرمی)` resolves LTR
 * under `dir="auto"`), and only a Persian-free formula is an LTR island.
 */
import { repairLatexEscapes } from '../../shared/markdown/repairLatexEscapes.ts'

export type FormulaItem =
  | { kind: 'text'; label: string | null; markdown: string; ltr: boolean }
  | { kind: 'vars'; label: string; rows: { symbol: string; meaning: string }[] }

const PERSIAN = /[؀-ۿ]/
/** Characters that only show up in LaTeX, not in a plain-text formula. */
const LATEX_HINT = /[\\^_{}]/

/** Internal plumbing that must never be shown to a student. */
const HIDDEN = new Set([
  'source_chunk_ids', 'chunk_ids', 'chunk_id', 'supported_by_chunk_ids',
  'correct_option', 'correct_answer',
])
const PROSE_LABEL: Record<string, string | null> = {
  text: null, title: 'عنوان', description: 'توضیح', explanation: 'توضیح', note: 'یادداشت',
}
const FORMULA_KEYS = new Set(['formula', 'latex', 'math', 'equation'])
const FORMULA_LIST_KEYS = new Set(['formulas', 'equations'])
const VAR_KEYS = new Set(['variables', 'defining_variables'])

/** One line per line: the model separates formulas with single newlines,
 *  which Markdown would otherwise run together into one paragraph. */
function hardBreaks(s: string): string {
  return s.replace(/([^\n])\n(?!\n)/g, '$1  \n')
}

/** The model sometimes doubles the backslash of a command (`\\frac`), which
 *  KaTeX reads as a line break followed by the letters «frac» in red. A
 *  formula box never wants a line break right before a command name. */
function repairCommands(s: string): string {
  return s.replace(/\\\\(?=[a-zA-Z])/g, '\\')
}

/** A formula string as Markdown plus its direction. */
function formula(raw: string, label: string | null): FormulaItem {
  const t = repairCommands(repairLatexEscapes(raw.trim()))
  if (t.includes('$') || PERSIAN.test(t)) {
    return { kind: 'text', label, markdown: hardBreaks(t), ltr: !PERSIAN.test(t) }
  }
  if (LATEX_HINT.test(t)) return { kind: 'text', label, markdown: `$$\n${t}\n$$`, ltr: true }
  return { kind: 'text', label, markdown: t, ltr: true }
}

/** A variable's symbol as inline math when it is Persian-free, else as text. */
function symbol(raw: string): string {
  const t = raw.trim()
  if (!t || PERSIAN.test(t) || t.includes('$')) return t
  return `$${t}$`
}

function str(v: unknown): string {
  return typeof v === 'string' ? v.trim() : typeof v === 'number' ? String(v) : ''
}

function varRows(v: unknown): { symbol: string; meaning: string }[] {
  if (!Array.isArray(v)) return []
  return v.map((row) => {
    if (typeof row === 'string') return { symbol: '', meaning: row.trim() }
    if (row && typeof row === 'object') {
      const o = row as Record<string, unknown>
      return {
        symbol: symbol(str(o.symbol) || str(o.name) || str(o.var)),
        meaning: str(o.meaning) || str(o.description) || str(o.definition),
      }
    }
    return { symbol: '', meaning: '' }
  }).filter((r) => r.symbol || r.meaning)
}

export function formulaBoxItems(data: Record<string, unknown>): FormulaItem[] {
  const items: FormulaItem[] = []
  for (const [key, value] of Object.entries(data)) {
    if (HIDDEN.has(key)) continue
    if (VAR_KEYS.has(key)) {
      if (typeof value === 'string' && value.trim()) {
        items.push(formula(value, 'متغیرها'))
      } else {
        const rows = varRows(value)
        if (rows.length) items.push({ kind: 'vars', label: 'متغیرها', rows })
      }
      continue
    }
    if (FORMULA_LIST_KEYS.has(key) && Array.isArray(value)) {
      for (const f of value) {
        if (str(f)) items.push(formula(str(f), null))
        else if (f && typeof f === 'object' && !Array.isArray(f)) {
          // {formula, description}: the pair, unlabelled — the list is the label
          for (const it of formulaBoxItems(f as Record<string, unknown>)) {
            items.push(it.kind === 'text' ? { ...it, label: null } : it)
          }
        }
      }
      continue
    }
    const s = str(value)
    if (!s) continue               // objects / empty values: never dump JSON
    if (FORMULA_KEYS.has(key)) items.push(formula(s, 'فرمول'))
    else items.push(formula(s, PROSE_LABEL[key] ?? null))
  }
  return items
}
