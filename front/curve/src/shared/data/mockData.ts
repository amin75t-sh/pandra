/**
 * Design-only mock data. Persian text + numerals are pre-rendered exactly as
 * they appear in `desin/app-ta/app.js` so screens match the source. When the
 * backend lands, swap these exports for API responses; the component shapes
 * won't change.
 *
 * Numerals are written here in Persian directly (matching the design) rather
 * than running ASCII numbers through `toFa`, so the data reads as authored.
 */

// ── Home ────────────────────────────────────────────────────────────────────
export interface DayGoal {
  minutesDone: number
  minutesTarget: number
  title: string
  subtitle: string
  xp: number
  streak: number
  level: number
}

export interface PlanItem {
  title: string
  time: string
  status: string
  active?: boolean
}

export const dayGoal: DayGoal = {
  minutesDone: 27,
  minutesTarget: 60,
  title: 'هدف امروز',
  subtitle: '۳۳ دقیقه دیگر تا حفظ روند پیوسته',
  xp: 340,
  streak: 12,
  level: 4,
}

export const homeGreeting = {
  name: 'علی',
  date: 'پنج‌شنبه، ۲۶ تیر · ۱۲ روز پیاپی',
}

export const homeTiles = [
  {
    kind: 'continue' as const,
    icon: 'focus' as const,
    title: 'ادامهٔ مطالعه',
    sub: 'ریاضی — تابع ترکیبی · ۲۵ دقیقه',
    href: '/app/focus',
    accent: true,
  },
  {
    kind: 'quiz' as const,
    icon: 'target' as const,
    title: 'آزمون سریع',
    sub: '۱۰ سؤال تطبیقی',
    href: '/app/quiz',
  },
  {
    kind: 'ask' as const,
    icon: 'chat' as const,
    title: 'از AI Teacher بپرس',
    sub: 'سؤال درسی بپرس یا نقشهٔ راه بساز',
    href: '/app/tutor',
    wide: true,
  },
]

export const homePlan: PlanItem[] = [
  { title: 'ریاضی — تابع', time: '۲۵ دقیقه', status: 'در حال انجام', active: true },
  { title: 'فیزیک — حرکت‌شناسی', time: '۲۰ دقیقه', status: 'بعدی' },
  { title: 'شیمی — استوکیومتری', time: '۱۵ دقیقه', status: 'برنامه‌ریزی‌شده' },
]

// ── Roadmaps (library + detail share this shape) ────────────────────────────
export type RoadmapState = 'active' | 'done'

export interface Roadmap {
  id: string
  title: string
  source: string
  /** 0–100 completion. */
  progress: number
  state: RoadmapState
  /** "از گفتگو" origin chip. */
  fromChat: boolean
  today?: boolean
  fresh?: boolean
}

export const roadmaps: Roadmap[] = [
  {
    id: 'physics-3-dynamics',
    title: 'فیزیک — فصل ۳: دینامیک',
    source: 'کتاب فیزیک ۲ · ۵ مرحله',
    progress: 32,
    state: 'active',
    fromChat: true,
    today: true,
  },
  {
    id: 'math-2-function',
    title: 'ریاضی — فصل ۲: تابع',
    source: 'کتاب ریاضی ۱ · ۶ مرحله',
    progress: 60,
    state: 'active',
    fromChat: true,
  },
  {
    id: 'chem-1-stoichiometry',
    title: 'شیمی — فصل ۱: استوکیومتری',
    source: 'کتاب شیمی ۲ · ۴ مرحله',
    progress: 15,
    state: 'active',
    fromChat: true,
  },
  {
    id: 'bio-5-genetics',
    title: 'زیست — فصل ۵: ژنتیک',
    source: 'کتاب زیست ۱ · ۵ مرحله',
    progress: 0,
    state: 'active',
    fromChat: true,
    fresh: true,
  },
  {
    id: 'physics-2-kinematics',
    title: 'فیزیک — فصل ۲: حرکت‌شناسی',
    source: 'کتاب فیزیک ۲ · ۴ مرحله',
    progress: 100,
    state: 'done',
    fromChat: true,
  },
  {
    id: 'math-1-sets',
    title: 'ریاضی — فصل ۱: مجموعه‌ها',
    source: 'کتاب ریاضی ۱ · ۳ مرحله',
    progress: 100,
    state: 'done',
    fromChat: true,
  },
]

// ── Roadmap detail ──────────────────────────────────────────────────────────
export type StepState = 'done' | 'active' | 'locked'

export interface RoadStep {
  n: number
  title: string
  meta: string
  state: StepState
  progress?: number
  time?: string
  xp?: number
  today?: boolean
  reward?: boolean
}

export const roadmapDetail = {
  id: 'physics-3-dynamics',
  title: 'دینامیک',
  subtitle: 'کتاب فیزیک ۲ — فصل ۳',
  goalTitle: 'آمادگی فصل ۳ دینامیک',
  progress: 32,
  kicker: 'ساخته‌شده در گفتگو · ۳ روز پیش',
  metrics: [
    { value: '۲ از ۵', label: 'مرحله' },
    { value: '۲۴ روز', label: 'تا آزمون' },
    { value: '۱۸۰', label: 'XP هدف' },
  ],
  steps: [
    { n: 1, title: 'قوانین نیوتن', meta: 'مفاهیم پایهٔ دینامیک', state: 'done', time: '۴۰ دقیقه', xp: 60 },
    { n: 2, title: 'تست‌های پایه', meta: '۶ تست از ۱۰ حل شده', state: 'active', progress: 60, time: '۲۵ دقیقه', xp: 40, today: true },
    { n: 3, title: 'آزمون هوشمند', meta: 'سنجش تطبیقی نقاط ضعف', state: 'locked', time: '۱۵ دقیقه', xp: 50 },
    { n: 4, title: 'مرور نقاط ضعف', meta: 'تمرین هدفمند روی خطاها', state: 'locked', time: '۳۰ دقیقه', xp: 45 },
    { n: 5, title: 'آزمون نهایی', meta: 'جمع‌بندی و آمادگی کامل', state: 'locked', time: '۴۵ دقیقه', xp: 80, reward: true },
  ] satisfies RoadStep[],
}

// ── Tutor chat ──────────────────────────────────────────────────────────────
export interface ChatMessage {
  author: 'ai' | 'user'
  text: string
}

export const chatSeed: ChatMessage[] = [
  {
    author: 'ai',
    text: 'تو در سوال‌های مربوط به تابع ترکیبی مشکل داشتی. می‌خوای اول ساده توضیح بدم یا مستقیم بریم سراغ مثال؟',
  },
  { author: 'user', text: 'اول توضیح ساده بده لطفاً' },
  {
    author: 'ai',
    text: 'حتماً. تابع ترکیبی یعنی ما یک تابع را داخل تابع دیگر قرار می‌دهیم. مثال ساده بزنیم؟',
  },
]

export const cannedAiReply =
  'خیلی خوب. مرحله‌به‌مرحله با هم جلو می‌ریم؛ اول یک مثال کوتاه می‌سازم و بعد ازت می‌خوام قدم بعدی را انتخاب کنی.'

// ── Quiz ────────────────────────────────────────────────────────────────────
export interface QuizAnswer {
  letter: 'A' | 'B' | 'C' | 'D'
  text: string
}

export const quizQuestion = {
  topic: 'ریاضی · تابع ترکیبی',
  difficulty: 'متوسط' as const,
  currentIndex: 3,
  total: 10,
  correctSoFar: 2,
  timerSeconds: 8 * 60 + 45,
  number: 'سؤال ۳',
  text: 'کدام گزینه درست است؟',
  preamble: 'اگر f(x) = 2x + 1 و g(x) = x² − 3x باشد،',
  prompt: '(f ∘ g)(x) کدام است؟',
  answers: [
    { letter: 'A', text: '2x² − 3x + 1' },
    { letter: 'B', text: '2x² − 6x + 1' },
    { letter: 'C', text: 'x² − 6x + 1' },
    { letter: 'D', text: '2x² − x − 3' },
  ] satisfies QuizAnswer[],
  correctLetter: 'B' as const,
  xpReward: 15,
}

// ── Result ──────────────────────────────────────────────────────────────────
export const quizResult = {
  score: 70,
  correct: 7,
  total: 10,
  strengths: ['مشتق ساده', 'معادلات درجه دو'],
  weaknesses: ['تابع ترکیبی', 'دامنه'],
  recommend: 'فردا ۲۰ دقیقه فقط روی تابع ترکیبی کار کن.',
}

// ── Profile ─────────────────────────────────────────────────────────────────
export interface Stat {
  icon: 'flame' | 'focus' | 'target'
  value: string
  label: string
}

export interface Badge {
  icon: 'flame' | 'medal' | 'correct' | 'bolt' | 'chart'
  label: string
  locked?: boolean
}

export interface Activity {
  icon: 'focus' | 'correct' | 'book'
  title: string
  time: string
  xp: string
}

export interface SettingRow {
  icon: 'target' | 'bell' | 'globe' | 'shield'
  label: string
  value?: string
}

export const profile = {
  initial: 'ع',
  name: 'علی رضایی',
  sub: 'پایهٔ یازدهم — رشتهٔ ریاضی',
  level: 4,
  xp: 340,
  xpToNext: 500,
  /** 0–100 progress to next level. */
  xpProgress: 68,
  stats: [
    { icon: 'flame', value: '۱۲', label: 'روز پیاپی' },
    { icon: 'focus', value: '۲۴', label: 'ساعت تمرکز' },
    { icon: 'target', value: '۸۶٪', label: 'دقت آزمون' },
  ] satisfies Stat[],
  badges: [
    { icon: 'flame', label: 'روند ۱۰ روزه' },
    { icon: 'medal', label: 'اولین نقشهٔ کامل' },
    { icon: 'correct', label: '۵۰ پاسخ درست' },
    { icon: 'bolt', label: '۵۰۰ XP', locked: true },
    { icon: 'chart', label: 'دقت ۹۵٪', locked: true },
  ] satisfies Badge[],
  activities: [
    { icon: 'focus', title: 'جلسه تمرکز کامل', time: 'امروز، ۱۲:۴۰', xp: '+۳۰ XP' },
    { icon: 'correct', title: 'پاسخ صحیح در آزمون', time: 'امروز، ۱۱:۱۵', xp: '+۲۰ XP' },
    { icon: 'book', title: 'مطالعه درس', time: 'دیروز، ۱۹:۳۰', xp: '+۱۵ XP' },
  ] satisfies Activity[],
  settings: [
    { icon: 'target', label: 'هدف روزانه', value: '۶۰ دقیقه' },
    { icon: 'bell', label: 'یادآوری‌های هوشمند', value: 'روشن' },
    { icon: 'globe', label: 'زبان', value: 'فارسی' },
    { icon: 'shield', label: 'حریم خصوصی' },
  ] satisfies SettingRow[],
}

// ── Notifications / alerts (in-app) ─────────────────────────────────────────
/** A single in-app alert. `kind` drives its icon + accent colour so the list
 * reads as categorised (review / streak / quiz / roadmap) rather than mono. */
export type AlertKind = 'review' | 'streak' | 'quiz' | 'roadmap'

export interface Notification {
  id: number
  kind: AlertKind
  title: string
  text: string
  time: string
  unread?: boolean
}

export const alerts: Notification[] = [
  {
    id: 1,
    kind: 'review',
    title: 'زمان مرور',
    text: 'الان بهترین زمان برای مرور تابع ترکیبیه. دیروز توی این مبحث ۳ اشتباه داشتی.',
    time: 'اکنون',
    unread: true,
  },
  {
    id: 2,
    kind: 'streak',
    title: 'روند پیوسته',
    text: 'فقط ۱۵ دقیقه مطالعه امروز باقی مونده تا روند پیوسته‌ات حفظ بشه.',
    time: '۱۰ دقیقه پیش',
    unread: true,
  },
  {
    id: 3,
    kind: 'quiz',
    title: 'آزمون هوشمند',
    text: 'آزمون هوشمند جدید برای شما آماده است. برو و نقاط ضعفت رو بهتر بشناس.',
    time: '۱ ساعت پیش',
    unread: true,
  },
  {
    id: 4,
    kind: 'roadmap',
    title: 'نقشهٔ راه',
    text: 'مرحلهٔ بعدی نقشهٔ «دینامیک» آماده است؛ امروز یک قدم جلوتر برو.',
    time: 'دیروز',
  },
]

// ── Focus session ───────────────────────────────────────────────────────────
export const focusSession = {
  topic: 'ریاضی — تابع',
  goal: 'هدف جلسه: حل ۱۰ تست تابع ترکیبی',
  startSeconds: 25 * 60,
  note: 'با کامل کردن این جلسه، روند پیوسته امروزت حفظ می‌شود.',
}
