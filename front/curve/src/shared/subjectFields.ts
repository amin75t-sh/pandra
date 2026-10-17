/**
 * Which tutor subjects belong to which high-school field (رشته), by the
 * subject's English id from `GET /tutor/subjects`. Used only to order the
 * picker: a learner's own subjects first, in study order.
 *
 * The lists hold the corpus subjects a learner of that field actually studies
 * (official 1405-1406 catalogue, mirrored by BOOK_MAJORS in ai/config/books.py),
 * core subjects first. General subjects every field shares (دفاعی، هنر، …)
 * are not listed: they fall into «درس‌های دیگر».
 */
const FIELD_SUBJECTS: Record<string, readonly string[]> = {
  'ریاضی و فیزیک': ['calculus', 'geometry', 'discrete_math', 'statistics_probability', 'math', 'physics', 'chemistry',
    'farsi', 'arabic', 'religion', 'english', 'writing', 'geology', 'lab', 'history', 'social_identity'],
  'علوم تجربی': ['biology', 'chemistry', 'physics', 'math', 'geology', 'lab', 'farsi', 'arabic', 'religion', 'english',
    'writing', 'history', 'social_identity'],
  'علوم انسانی': ['math_statistics', 'literary_sciences', 'farsi', 'arabic', 'religion', 'english', 'writing',
    'humanities_history', 'geography', 'sociology', 'economics', 'logic', 'philosophy', 'psychology',
    'cultural_analysis'],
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
