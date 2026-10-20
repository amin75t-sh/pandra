import type { CatalogExam, FinalExamAttempt, ReportReason, TextbookRef, Track } from './finalExamApi'

export const SCORE_STEP = 0.25

const FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹'
const fa = (v: string | number) => String(v).replace(/[0-9]/g, (d) => FA_DIGITS[Number(d)])

export const TRACK_LABELS: Record<Track, string> = { riazi: 'ریاضی', tajrobi: 'تجربی', ensani: 'انسانی' }

export const isTrack = (v: unknown): v is Track => v === 'riazi' || v === 'tajrobi' || v === 'ensani'

const FIELD_TRACKS: Record<string, Track> = { 'ریاضی و فیزیک': 'riazi', 'علوم تجربی': 'tajrobi', 'علوم انسانی': 'ensani' }

/** The profile's رشته (FIELD_OPTIONS) as an exam track; null when unknown. */
export const trackOfField = (field: string | null | undefined): Track | null => (field && FIELD_TRACKS[field]) || null

/** Tells apart two exams of one subject and one session (e.g. فیزیک ۱ ریاضی / تجربی):
 * the رشته label, or '' when the session label is already unique in the list. */
export function trackSuffix(e: Pick<CatalogExam, 'id' | 'sessionLabel' | 'tracks'>, all: Pick<CatalogExam, 'id' | 'sessionLabel'>[]): string {
  if (!all.some((x) => x.id !== e.id && x.sessionLabel === e.sessionLabel)) return ''
  const labels = e.tracks.filter(isTrack).map((t) => TRACK_LABELS[t])
  return labels.length ? labels.join(' و ') : ''
}

/** Every self-score a question allows: 0, 0.25, … up to its بارم. */
export function scoreSteps(max: number): number[] {
  const n = Math.round(max / SCORE_STEP)
  return Array.from({ length: n + 1 }, (_, i) => i * SCORE_STEP)
}

export const formatScore = (n: number): string => String(Math.round(n * 100) / 100)

export function attemptProgress(a: FinalExamAttempt) {
  const live = a.questions.filter((q) => !q.underReview)   // hidden questions can't be revealed or scored
  const revealed = live.filter((q) => q.revealed).length
  const scored = live.filter((q) => q.selfScore !== null).length
  return { revealed, scored, total: live.length, allScored: scored === live.length }
}

export const canReveal = (a: FinalExamAttempt): boolean => a.mode === 'chapter' || a.finishedAt !== null

export function examBadge(e: Pick<CatalogExam, 'isFree' | 'locked' | 'isFreePick'>): 'free' | 'pick' | 'locked' | 'open' {
  if (e.isFree) return 'free'
  if (e.isFreePick) return 'pick'
  return e.locked ? 'locked' : 'open'
}

export const REPORT_REASON_LABELS: Record<ReportReason, string> = {
  text: 'متن سؤال اشتباه است',
  answer: 'پاسخ رسمی اشتباه است',
  score: 'بارم اشتباه است',
  figure: 'شکل مشکل دارد',
  other: 'مشکل دیگر',
}

/** The backend stores naive UTC (SQLite drops the zone). A bare timestamp is UTC, not local. */
export function parseServerTime(s: string): number {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(s)
  const trimmed = s.replace(/(\.\d{3})\d+/, '$1')   // microseconds -> milliseconds
  return Date.parse(hasZone ? trimmed : `${trimmed}Z`)
}

export function remainingSeconds(startedAt: string, durationMinutes: number, now: number): number {
  const end = parseServerTime(startedAt) + durationMinutes * 60_000
  return Math.max(0, Math.round((end - now) / 1000))
}

export function formatClock(totalSeconds: number): string {
  const h = Math.floor(totalSeconds / 3600)
  const m = Math.floor((totalSeconds % 3600) / 60)
  const s = totalSeconds % 60
  const two = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${two(m)}:${two(s)}`
}

export function refLabel(r: TextbookRef): string {
  return r.chapter ? `${r.book}، فصل ${fa(r.chapter)}، ص ${fa(r.page)}` : `${r.book}، ص ${fa(r.page)}`
}
