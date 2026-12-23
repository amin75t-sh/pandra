import { SUBJECT_GLYPHS, type SubjectGlyph } from './lineGlyphs.ts'

/** Persian subject labels (ai/config/subjects.py) → their glyph key. */
const BY_LABEL: Record<string, SubjectGlyph> = {
  'شیمی': 'chemistry', 'فیزیک': 'physics', 'ریاضی': 'math', 'عربی': 'arabic', 'زیست‌شناسی': 'biology',
  'فارسی': 'farsi', 'دفاعی': 'defense', 'آمادگی دفاعی': 'defense', 'کارآفرینی': 'entrepreneurship',
  'جغرافیا': 'geography', 'آزمایشگاه علوم تجربی': 'lab', 'سواد رسانه‌ای': 'media_literacy',
  'دین و زندگی': 'religion', 'نگارش': 'writing', 'زبان انگلیسی': 'english', 'هنر': 'art',
  'تاریخ معاصر': 'history', 'زمین‌شناسی': 'geology', 'انسان و محیط زیست': 'human_environment',
  'مدیریت خانواده و سبک زندگی': 'family_life', 'سلامت و بهداشت': 'health', 'هویت اجتماعی': 'social_identity',
  'حسابان': 'calculus', 'هندسه': 'geometry', 'آمار و احتمال': 'statistics_probability',
  'ریاضیات گسسته': 'discrete_math', 'ریاضی و آمار': 'math_statistics', 'علوم و فنون ادبی': 'literary_sciences',
  'اقتصاد': 'economics', 'منطق': 'logic', 'فلسفه': 'philosophy', 'روان‌شناسی': 'psychology',
  'جامعه‌شناسی': 'sociology', 'تاریخ': 'humanities_history', 'تحلیل فرهنگی': 'cultural_analysis',
  // Primary V2 subject ids and labels (reuse existing line glyphs).
  'quran': 'religion', 'gifts': 'religion', 'science': 'lab',
  'social_studies': 'geography', 'thinking_research': 'logic', 'work_technology': 'entrepreneurship',
  'آموزش قرآن': 'religion', 'هدیه‌های آسمان': 'religion', 'علوم تجربی': 'lab',
  'مطالعات اجتماعی': 'geography', 'تفکر و پژوهش': 'logic', 'کار و فناوری': 'entrepreneurship',
}

/** A subject's glyph from its `subject_en` code («physics»), its label («فیزیک»)
 * or a titled label («فیزیک ۳», «زیست‌شناسی ۲»); a book for anything unknown. */
export function subjectGlyph(subject: string | null | undefined): SubjectGlyph {
  if (!subject) return 'subject_default'
  if (subject in SUBJECT_GLYPHS) return subject as SubjectGlyph
  const label = subject.replace(/[\s‌]*[۰-۹0-9]+$/, '').trim()
  return BY_LABEL[label] ?? BY_LABEL[subject] ?? 'subject_default'
}
