import type { Capabilities, GradeChoice } from '../../shared/api/authApi'

const labels = [
  'اول',
  'دوم',
  'سوم',
  'چهارم',
  'پنجم',
  'ششم',
  'هفتم',
  'هشتم',
  'نهم',
  'دهم',
  'یازدهم',
  'دوازدهم',
]
export function gradeChoices(data: Pick<Capabilities, 'primary_grades' | 'grades'>): GradeChoice[] {
  return labels.map((label, index) => {
    const grade = index + 1
    const option = data.grades?.find((item) => item.grade === grade)
    if (option) return option
    return { label, grade, requires_field: grade >= 10, state: 'retry' }
  })
}

export function destination(value: unknown): string | null {
  if (typeof value !== 'string' || /[\\#]|\.\.|%2e/i.test(value.split('?')[0])) return null
  return /^\/(notifications|app\/(roadmap|learn|profile|progress|plans|tutor|focus|exams|daily-challenge|final-exams|quiz|result|competition)(\/[^?]*)?)(\?.*)?$/.test(
    value,
  )
    ? value
    : null
}

export function latestChat<T extends { message_count: number }>(chats: T[]) {
  return chats.find((chat) => chat.message_count > 0) ?? null
}
