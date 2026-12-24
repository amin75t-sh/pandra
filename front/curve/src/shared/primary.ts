/**
 * Grade-aware Primary V2 helpers (grades 3–6) shared by onboarding, account
 * settings and the tutor picker. Pure functions so they are unit-tested on
 * Node without a browser.
 */
import type { SubjectInfo } from './api/tutorApi'

export interface PrimaryCapabilities {
  primary_grades: string[]
  primary_active: boolean
  primary_learning: boolean
}

export interface PrimaryUserLike {
  id?: string
  grade?: string | null
  field?: string | null
}

export const EMPTY_CAPABILITIES: PrimaryCapabilities = {
  primary_grades: [],
  primary_active: false,
  primary_learning: false,
}

export const PRIMARY_GRADE_OPTIONS = [
  { code: '3', value: 'سوم', label: 'سوم' },
  { code: '4', value: 'چهارم', label: 'چهارم' },
  { code: '5', value: 'پنجم', label: 'پنجم' },
  { code: '6', value: 'ششم', label: 'ششم' },
] as const

export const HIGH_SCHOOL_GRADE_OPTIONS = [
  { value: 'دهم', label: 'دهم' },
  { value: 'یازدهم', label: 'یازدهم' },
  { value: 'دوازدهم', label: 'دوازدهم' },
]

export const PRIMARY_SUBJECT_LABELS: Record<string, string> = {
  quran: 'آموزش قرآن',
  gifts: 'هدیه‌های آسمان',
  farsi: 'فارسی',
  writing: 'نگارش',
  math: 'ریاضی',
  science: 'علوم تجربی',
  social_studies: 'مطالعات اجتماعی',
  thinking_research: 'تفکر و پژوهش',
  work_technology: 'کار و فناوری',
}

export const PRIMARY_SUBJECT_IDS = new Set(Object.keys(PRIMARY_SUBJECT_LABELS))

const LABEL_TO_ID: Record<string, string> = Object.fromEntries(
  Object.entries(PRIMARY_SUBJECT_LABELS).flatMap(([id, label]) => [
    [label, id],
    [label.replace(/\u200c/g, ' '), id],
  ]),
)

const GRADE_WORDS: Record<string, string> = {
  سوم: '3', چهارم: '4', پنجم: '5', ششم: '6',
  '3': '3', '4': '4', '5': '5', '6': '6',
  '۳': '3', '۴': '4', '۵': '5', '۶': '6',
}

/** Normalize a profile grade to its ASCII primary code `"3"`..`"6"` or null. */
export function primaryGradeCode(raw: string | null | undefined): string | null {
  if (!raw) return null
  let text = String(raw).replace(/\u200c/g, ' ').trim().replace(/\s+/g, ' ')
  for (const prefix of ['پایه', 'کلاس']) {
    if (text.startsWith(prefix + ' ')) text = text.slice(prefix.length).trim()
  }
  const words = text.split(' ')
  if (words.length >= 2 && ['دبستان', 'ابتدایی'].includes(words[words.length - 1])) {
    text = words.slice(0, -1).join(' ')
  }
  if (['دهم', 'یازدهم', 'دوازدهم', '10', '11', '12'].includes(text)) return null
  return GRADE_WORDS[text] ?? null
}

export function isPrimaryGrade(raw: string | null | undefined): boolean {
  return primaryGradeCode(raw) !== null
}

export function isPrimaryUser(user: PrimaryUserLike | null | undefined): boolean {
  return isPrimaryGrade(user?.grade)
}

export function primaryGradeLabel(codeOrLabel: string | null | undefined): string | null {
  const code = primaryGradeCode(codeOrLabel)
  if (!code) return null
  return PRIMARY_GRADE_OPTIONS.find((g) => g.code === code)?.label ?? null
}

/**
 * Grade options for onboarding/account editing: primary grades the server says
 * this learner may pick, plus high-school grades. When capabilities are off or
 * unavailable, a learner who ALREADY has a primary grade keeps that option
 * visible; a high-school learner still gets exactly the three V1 options.
 */
export function gradeOptions(
  capabilities: PrimaryCapabilities | null | undefined,
  user: PrimaryUserLike | null | undefined,
): { value: string; label: string }[] {
  const primaryValues: string[] = []
  for (const raw of capabilities?.primary_grades ?? []) {
    const label = primaryGradeLabel(raw)
    if (label && !primaryValues.includes(label)) primaryValues.push(label)
  }
  const current = primaryGradeLabel(user?.grade)
  if (current && !primaryValues.includes(current)) primaryValues.unshift(current)
  // Keep canonical order سوم..ششم for configured primary options.
  const orderedPrimary = PRIMARY_GRADE_OPTIONS
    .map((g) => g.label)
    .filter((label) => primaryValues.includes(label))
  return [
    ...orderedPrimary.map((label) => ({ value: label, label })),
    ...HIGH_SCHOOL_GRADE_OPTIONS.map((o) => ({ ...o })),
  ]
}

export interface ProfileDraft {
  display_name?: string | null
  grade?: string | null
  field?: string | null
}

/** PATCH /api/auth/me payload: primary grades always send field: null. */
export function profilePayload(draft: ProfileDraft) {
  const grade = (draft.grade ?? '').trim()
  const primary = isPrimaryGrade(grade)
  return {
    display_name: (draft.display_name ?? '').trim(),
    grade,
    field: primary ? null : (draft.field ?? '').trim(),
  }
}

export function primarySubjectId(subject: SubjectInfo): string | null {
  if (PRIMARY_SUBJECT_IDS.has(subject.subject_en)) return subject.subject_en
  const label = (subject.subject ?? '').trim()
  return LABEL_TO_ID[label] ?? LABEL_TO_ID[label.replace(/\u200c/g, ' ')] ?? null
}

/**
 * Subjects visible to a primary learner: only ready primary subjects of the
 * server-provided list. Never falls back to the whole high-school subject list.
 */
export function visibleSubjects<T extends SubjectInfo>(
  subjects: T[],
  user: PrimaryUserLike | null | undefined,
): T[] {
  if (!isPrimaryUser(user)) return subjects
  return subjects.filter(
    (s) => s.available && s.for_learner !== false && primarySubjectId(s) !== null,
  )
}

/** Storage keys/prefixes cleared when the account or grade changes. */
export const PRIMARY_CACHE_EXACT_KEYS = ['ta.tutor.lastSession', 'ta.primary.subjects']
export const PRIMARY_CACHE_PREFIXES = [
  'tutor.draft.',
  'ta.primary.',
  'ta.tutor.image',
  'tutor.image',
  'ta.primaryImageUrls',
]

interface StorageLike {
  length: number
  key(index: number): string | null
  removeItem(key: string): void
}

export interface CacheEnv {
  localStorage?: StorageLike
  sessionStorage?: StorageLike
}

function clearStore(store?: StorageLike): void {
  if (!store || typeof store.key !== 'function') return
  const doomed: string[] = []
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i)
    if (!key) continue
    if (
      PRIMARY_CACHE_EXACT_KEYS.includes(key) ||
      PRIMARY_CACHE_PREFIXES.some((prefix) => key.startsWith(prefix))
    ) {
      doomed.push(key)
    }
  }
  for (const key of doomed) store.removeItem(key)
}

/**
 * Clear subject cache, remembered tutor chat id, drafts and temporary image
 * URLs after an account/grade switch. Safe when browser storage is absent.
 * Unrelated storage keys are preserved.
 */
export function clearPrimaryCaches(env?: CacheEnv): void {
  const resolved: CacheEnv =
    env ??
    (typeof globalThis !== 'undefined'
      ? (globalThis as unknown as CacheEnv)
      : {})
  clearStore(resolved.localStorage)
  clearStore(resolved.sessionStorage)
}

/** Stable identity/grade part of the profile worth invalidating caches for. */
export function profileScope(user: PrimaryUserLike | null | undefined): string {
  if (!user) return ''
  return `${user.id ?? ''}:${(user.grade ?? '').trim()}`
}

/**
 * True only when the confirmed server profile represents a real account
 * (id) change or a grade change. A name-only edit, cancel or failed save must
 * preserve drafts and the last chat.
 */
export function shouldClearPrimaryCaches(
  previous: PrimaryUserLike | null | undefined,
  confirmed: PrimaryUserLike | null | undefined,
): boolean {
  if (!confirmed) return false
  if (!previous) return true
  const prevId = previous.id ?? ''
  const nextId = confirmed.id ?? ''
  if (prevId !== nextId) return true
  return (previous.grade ?? '').trim() !== (confirmed.grade ?? '').trim()
}

export interface ProfileUpdateFn<T extends PrimaryUserLike = PrimaryUserLike> {
  (payload: { display_name: string; grade: string; field: string | null }): Promise<T> | T
}

/**
 * Persist a profile edit and only clear private caches after a successful
 * server response that actually changed account identity or grade.
 * Throws on save failure without touching storage.
 */
export async function saveProfileWithCachePolicy<T extends PrimaryUserLike>(
  previous: T | null | undefined,
  draft: ProfileDraft,
  update: ProfileUpdateFn<T>,
  env?: CacheEnv,
): Promise<{ user: T; cleared: boolean }> {
  const confirmed = await update(profilePayload(draft))
  const cleared = shouldClearPrimaryCaches(previous, confirmed)
  if (cleared) clearPrimaryCaches(env)
  return { user: confirmed, cleared }
}
