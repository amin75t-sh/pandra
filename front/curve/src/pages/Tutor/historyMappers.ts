import type { ChatSession } from '../../shared/api/tutorApi'
import { relativeFa } from '../../utils/faDate.ts'

/** One row of the history list, already shaped for rendering. */
export interface HistoryRow {
  id: string
  subject: string
  title: string
  preview: string
  when: string
  count: number
}

const PREVIEW_CHARS = 60
/** A chat with no user message yet has no title of its own. */
const UNTITLED = 'گفتگوی جدید'

function oneLine(text: string): string {
  const clean = text.replace(/\s+/g, ' ').trim()
  return clean.length > PREVIEW_CHARS ? `${clean.slice(0, PREVIEW_CHARS)}…` : clean
}

/** Shape a session for the history list. `updated_at` is the age that matters —
 * the list is ordered by last use, so showing creation time would contradict
 * the order the rows appear in. */
export function toHistoryRow(s: ChatSession, now: Date = new Date()): HistoryRow {
  const stamp = s.updated_at ?? s.created_at
  return {
    id: s.id,
    subject: s.subject,
    title: s.title?.trim() || UNTITLED,
    preview: oneLine(s.last_message_preview ?? ''),
    when: stamp ? relativeFa(stamp, now) : '',
    count: s.message_count ?? 0,
  }
}

/** Client-side subject narrowing for the filter chips. `null` is the «همه»
 * chip and must not filter anything out. */
export function filterBySubject(rows: ChatSession[], subject: string | null): ChatSession[] {
  return subject ? rows.filter((r) => r.subject === subject) : rows
}
