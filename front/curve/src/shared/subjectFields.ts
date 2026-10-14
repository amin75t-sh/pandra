/**
 * Which tutor subjects belong to which high-school field (رشته), by the
 * subject's English id from `GET /tutor/subjects`. Used only to put a
 * learner's own subjects first; every subject stays pickable.
 *
 * The lists hold the corpus subjects a learner of that field actually studies,
 * core subjects first. General subjects every field shares (دفاعی، هنر، …)
 * are not listed: they fall into «درس‌های دیگر».
 */
const FIELD_SUBJECTS: Record<string, readonly string[]> = {
  'ریاضی و فیزیک': ['math', 'physics', 'chemistry', 'farsi', 'arabic', 'religion', 'english', 'writing', 'geology'],
  'علوم تجربی': ['biology', 'chemistry', 'physics', 'math', 'geology', 'lab', 'farsi', 'arabic', 'religion', 'english', 'writing'],
  'علوم انسانی': ['farsi', 'arabic', 'religion', 'english', 'writing', 'history', 'geography', 'math', 'social_identity'],
}

/** Split subjects into the learner's field (in study order) and the rest
 * (original order). With no known field everything is in `rest`. */
export function splitSubjectsByField<T extends { subject_en: string }>(
  subjects: T[],
  field: string | null | undefined,
): { mine: T[]; rest: T[] } {
  const order = (field && FIELD_SUBJECTS[field]) || []
  if (order.length === 0) return { mine: [], rest: subjects }
  const rank = new Map(order.map((id, i) => [id, i]))
  const mine = subjects.filter((s) => rank.has(s.subject_en))
    .sort((a, b) => (rank.get(a.subject_en) ?? 0) - (rank.get(b.subject_en) ?? 0))
  const rest = subjects.filter((s) => !rank.has(s.subject_en))
  return { mine, rest }
}
