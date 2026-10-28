import type {
  AttemptQuestion, CatalogExam, CatalogSubject, FinalExamAttempt, ReportReason, SelfGrade, TextbookRef, Track,
} from './finalExamApi'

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

/** Up to three decimals: «نصفه» of a 1.25 question is 0.625, exactly. */
export const formatScore = (n: number): string => String(Math.round(n * 1000) / 1000)

/** A score for display: Persian digits and the Persian decimal mark (۱۴٫۵). */
export const faScore = (n: number): string => fa(formatScore(n)).replace('.', '٫')

export const GRADE_LABELS: Record<SelfGrade, string> = { full: 'درست', half: 'نصفه', zero: 'غلط' }

export function gradeScore(grade: SelfGrade, max: number): number {
  return grade === 'full' ? max : grade === 'half' ? max / 2 : 0
}

/** Questions graded نصفه or غلط, in paper order. */
export const mistakesOf = (a: FinalExamAttempt): AttemptQuestion[] =>
  a.questions.filter((q) => !q.underReview && (q.selfGrade === 'half' || q.selfGrade === 'zero'))

/** Index of the first visible question with no grade yet, or -1. */
export const firstUngraded = (a: FinalExamAttempt): number =>
  a.questions.findIndex((q) => !q.underReview && q.selfScore === null)

/** Seconds left now, from the server's figure and when it arrived; frozen while paused. */
export function clockNow(remaining: number, receivedAt: number, now: number, paused: boolean): number {
  if (paused) return remaining
  return Math.max(0, remaining - Math.floor((now - receivedAt) / 1000))
}

/** «۴۲ دقیقه» — whole minutes, rounded up so «۰ دقیقه» never shows while time is left. */
export const minutesFa = (seconds: number): string => `${fa(Math.ceil(seconds / 60))} دقیقه`

/** What a catalog exam row says about the learner's standing with it. */
export type ExamTag = 'progress' | 'done' | 'free' | 'pick' | 'claim' | 'locked' | 'open'

export function examTag(e: CatalogExam, s: Pick<CatalogSubject, 'canPickFree'>): ExamTag {
  const last = e.lastAttempt
  if (last) return last.status === 'in_progress' ? 'progress' : 'done'
  if (e.isFree) return 'free'
  if (e.isFreePick) return 'pick'
  if (e.locked) return s.canPickFree ? 'claim' : 'locked'
  return 'open'
}

/** The tag's text. `done` shows the score once graded. */
export function examTagLabel(tag: ExamTag, e: CatalogExam): string {
  switch (tag) {
    case 'progress': return 'نیمه‌کاره · ادامه'
    case 'done': return e.lastAttempt?.gradedAt
      ? `${faScore(e.lastAttempt.totalScore)} از ${faScore(e.lastAttempt.maxTotal || e.totalScore)}`
      : 'تموم‌شده'
    case 'free': return 'رایگان'
    case 'pick': return 'رایگانِ تو'
    case 'claim': return 'رایگان'
    case 'locked': return 'قفل · اشتراک'
    default: return ''
  }
}

/** The subject card's chip: one free exam left, already used, or nothing (subscribers). */
export function freeChip(s: Pick<CatalogSubject, 'canPickFree' | 'freePickExamId' | 'chaptersLocked'>): string | null {
  if (!s.chaptersLocked) return null        // entitled: every exam is open
  if (s.canPickFree) return '۱ رایگان داری'
  return s.freePickExamId ? 'رایگانت استفاده شد' : null
}

/** «نیمه‌کاره · ۴۲ دقیقه وقت مونده · ۲ سؤال علامت‌دار» and friends. */
export function attemptLine(a: { status: string; remainingSeconds: number | null; flagCount: number; unreviewedMistakes: number; gradedAt?: string | null }): string {
  if (a.status === 'in_progress') {
    const parts = [a.remainingSeconds === 0 ? 'وقتش تموم شده' : `${minutesFa(a.remainingSeconds ?? 0)} وقت مونده`]
    if (a.flagCount > 0) parts.push(`${fa(a.flagCount)} سؤال علامت‌دار`)
    return parts.join(' · ')
  }
  if (a.status === 'finished') return 'تموم‌شده · هنوز تصحیح نکردی'
  return a.unreviewedMistakes > 0 ? `${fa(a.unreviewedMistakes)} اشتباه مرورنشده` : 'همه‌ی اشتباه‌ها مرور شد'
}

/** A one-line, markdown-free preview of a question body. */
export function questionPreview(md: string, max = 80): string {
  const flat = md.replace(/<[^>]+>/g, ' ').replace(/[*_`#>$\\]/g, '').replace(/\s+/g, ' ').trim()
  return flat.length > max ? `${flat.slice(0, max)}…` : flat
}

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
