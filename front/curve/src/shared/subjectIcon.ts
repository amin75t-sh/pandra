import type { IconName } from './icons/AppIcon'

/**
 * Per-subject icon, shared by every screen that shows a subject badge
 * (lesson, roadmap detail). Deliberately NOT a per-subject colour — the
 * app's 70/20/10 teal/amber/coral palette stays fixed regardless of subject;
 * only the icon + label change, so subjects read as distinct without the UI
 * turning into a rainbow of hues.
 */
const SUBJECT_ICON: Record<string, IconName> = {
  'شیمی': 'flask',
  'ریاضی': 'chart',
  'فیزیک': 'bolt',
  'فارسی': 'book',
  'زیست': 'book',
}

export const subjectIcon = (subject: string | null | undefined): IconName =>
  (subject && SUBJECT_ICON[subject]) || 'book'
