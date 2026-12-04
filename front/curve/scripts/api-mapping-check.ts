/**
 * Deterministic checks for the backend→UI mapping layer (no browser needed).
 * Runs under Node's built-in TypeScript type-stripping:  `node scripts/api-mapping-check.ts`.
 *
 * Covers: API response mapping (list item → card, node → step), pending-node
 * hydration hint, and backend grounding/error mapping (lesson notice). Component
 * behaviours (loading/empty/optimistic rollback) are exercised by the prod build
 * + manual smoke; these are the pure, unit-checkable pieces.
 */
import assert from 'node:assert/strict'
import {
  mapListItemToCard,
  mapNodeToStep,
  mapNodesToSteps,
  currentStepIndex,
  firstOpenNode,
  lessonGroundingNotice,
  roadmapRebuildAction,
  LEVEL_LABEL,
} from '../src/shared/api/roadmapMappers.ts'
import {
  mapCatalogToBookOptions,
  chaptersForBook,
  jobStatusMessage,
  isJobTerminal,
  diagnosticProgressLabel,
  mapNodesToPreviewRows,
  totalMinutesLabel,
  sourcesForStage,
  sourceCitationLabel,
  stageKindLabel,
  mapOperationsToRows,
  totalMinutesAfterSelection,
  currentNode,
  nodeStatusToBookmarkState,
} from '../src/shared/api/adaptiveLearningMappers.ts'
import { toHistoryRow, filterBySubject, plainPreview } from '../src/pages/Tutor/historyMappers.ts'
import { formulaBoxItems } from '../src/pages/Lesson/formulaBox.ts'
import { repairLatexEscapes } from '../src/shared/markdown/repairLatexEscapes.ts'
import { splitSubjectsByField } from '../src/shared/subjectFields.ts'
import {
  formatToman,
  tutorAllowanceLine,
  currentCapLabel,
  bambooUseLines,
  packUnitPriceLabel,
  bestValuePackId,
  planDurationLabel,
  featureUsageLine,
  planExpiryLabel,
  resetsAtLabel,
  upgradeSheetCopy,
  mockPayReturnUrl,
  paymentCallbackCopy,
  planFeatureLines,
  planMonthlyPriceLabel,
  planSavingLabel,
  plansThatHelp,
  storePaymentCopy,
  formatBamboo,
  bambooOfferLine,
  spendCheck,
  ROADMAP_GENERATE_FEATURE_KEY,
  packsThatHelp,
  bambooArrived,
  splitByPeriod,
  planTier,
  monthlyRials,
  bambooPerMonth,
  honestDiscount,
  creditsWallLine,
  bambooBreakdownLines,
  replacesPaidPlan,
  planCardAllowanceLine,
  tomanAmount,
  discountPercent,
  bambooPrices,
  planUnitPriceLabel,
  bambooWorthLabel,
  planExtraLabels,
  planUnlockLabels,
  crossSellPlan,
  planPeriodLabel,
} from '../src/shared/api/billingMappers.ts'
import {
  scoreSteps, formatScore, attemptProgress, canReveal, examBadge, parseServerTime,
  remainingSeconds, formatClock, refLabel, isTrack, REPORT_REASON_LABELS, trackOfField, trackSuffix,
  faScore, gradeScore, mistakesOf, firstUngraded, clockNow, minutesFa, examTag, examTagLabel, freeChip,
  attemptLine, questionPreview,
} from '../src/shared/api/finalExamMappers.ts'
import { subjectGlyph } from '../src/shared/icons/subjectGlyph.ts'
import { SUBJECT_GLYPHS } from '../src/shared/icons/lineGlyphs.ts'
import {
  parseReferralParam, isReferralFresh, referralStatusLabel, referralShareText,
} from '../src/shared/referral/referral.ts'

let passed = 0
function check(name: string, fn: () => void) {
  fn()
  passed += 1
  console.log(`  PASS  ${name}`)
}

// ---- list item -> card ------------------------------------------------------
check('maps a list item to the card shape', () => {
  const card = mapListItemToCard({
    roadmap_id: 'r1',
    roadmap_title: 'استوکیومتری',
    level: 'beginner',
    user_request: 'فصل اسید',
    selected_book: 'شیمی ۳',
    selected_grade: '12',
    created_at: '2026-01-01T00:00:00',
  })
  assert.equal(card.id, 'r1')
  assert.equal(card.title, 'استوکیومتری')
  assert.equal(card.source, `شیمی ۳، ${LEVEL_LABEL.beginner}`)
  assert.equal(card.progress, 0)
  assert.equal(card.state, 'active')
  assert.equal(card.fromChat, true)
})

check('a card shows the share of finished steps and is done when all are', () => {
  const item = {
    roadmap_id: 'r3', roadmap_title: 'x', level: 'beginner', user_request: 'x',
    selected_book: null, selected_grade: null, created_at: '2026-01-01T00:00:00',
  }
  const half = mapListItemToCard({ ...item, node_count: 6, completed_count: 2 })
  assert.equal(half.progress, 33)
  assert.equal(half.state, 'active')
  const all = mapListItemToCard({ ...item, node_count: 6, completed_count: 6 })
  assert.equal(all.progress, 100)
  assert.equal(all.state, 'done')
})

check('falls back to user_request + generic source when fields are empty', () => {
  const card = mapListItemToCard({
    roadmap_id: 'r2',
    roadmap_title: '   ',
    level: 'unknown_level',
    user_request: 'مثلثات',
    selected_book: null,
    selected_grade: null,
    created_at: '2026-01-01T00:00:00',
  })
  assert.equal(card.title, 'مثلثات')
  // no book; unknown level passes through as its own label
  assert.equal(card.source, 'unknown_level')
})

// ---- node -> step -----------------------------------------------------------
check('maps a ready node to a step with description meta', () => {
  const step = mapNodeToStep(
    {
      id: 'n1', node_key: 'n1', order: 1, header: 'اسید چیست',
      description: 'تعریف اسید', learning_goal: 'هدف', prerequisites: [],
      estimated_difficulty: 'easy', content_types_to_retrieve: [], rag_task: null,
      completion_check: '', detail_status: 'ready',
    },
    'active',
  )
  assert.equal(step.n, 1)
  assert.equal(step.title, 'اسید چیست')
  assert.equal(step.meta, 'تعریف اسید')
  assert.equal(step.state, 'active')
})

check('pending node gets a "tap to open" hint', () => {
  const step = mapNodeToStep(
    {
      id: 'n2', node_key: 'n2', order: 2, header: 'باز چیست',
      description: '', learning_goal: '', prerequisites: [],
      estimated_difficulty: 'medium', content_types_to_retrieve: [], rag_task: null,
      completion_check: '', detail_status: 'pending',
    },
    'locked',
  )
  assert.equal(step.meta, 'برای دیدن درس این مرحله، بازش کن')
})

check('a roadmap is a staircase: done steps, one current step, the rest locked', () => {
  const node = (id: string, completed: boolean) => ({
    id, node_key: id, order: 1, header: id, description: '', learning_goal: '',
    prerequisites: [], estimated_difficulty: 'easy' as const, content_types_to_retrieve: [],
    rag_task: null, completion_check: '', detail_status: 'ready', completed,
  })
  const nodes = [node('a', true), node('b', false), node('c', false)]
  assert.deepEqual(mapNodesToSteps(nodes).map((st) => st.state), ['done', 'active', 'locked'])
  assert.equal(currentStepIndex(nodes), 1)
  assert.equal(firstOpenNode(nodes)?.id, 'b')
  // A later step that was already opened stays open rather than locking.
  const opened = [node('a', false), { ...node('b', false), has_lesson: true }, node('c', false)]
  assert.deepEqual(mapNodesToSteps(opened).map((st) => st.state), ['active', 'open', 'locked'])
  const allDone = [node('a', true), node('b', true)]
  assert.deepEqual(mapNodesToSteps(allDone).map((st) => st.state), ['done', 'done'])
  assert.equal(firstOpenNode(allDone), null)
})

// ---- lesson grounding / backend state mapping -------------------------------
check('insufficient grounding -> coral notice', () => {
  const notice = lessonGroundingNotice({
    context_status: 'insufficient',
    grounding_status: 'not_enough_rag_context',
  })
  assert.ok(notice && notice.includes('محتوای کافی'))
})

check('partial grounding -> soft notice', () => {
  const notice = lessonGroundingNotice({
    context_status: 'partial',
    grounding_status: 'partially_grounded',
  })
  assert.ok(notice && notice.includes('تا حدی'))
})

check('fully grounded -> no notice', () => {
  const notice = lessonGroundingNotice({
    context_status: 'sufficient',
    grounding_status: 'fully_grounded',
  })
  assert.equal(notice, null)
})

check('legacy roadmap requests an explicit rebuild', () => {
  assert.deepEqual(
    roadmapRebuildAction({ needs_rebuild: true, replacement_roadmap_id: null }),
    { kind: 'rebuild' },
  )
})

check('completed replacement redirects before another rebuild', () => {
  assert.deepEqual(
    roadmapRebuildAction({ needs_rebuild: true, replacement_roadmap_id: 'new-id' }),
    { kind: 'redirect', roadmapId: 'new-id' },
  )
})

check('evidence roadmap needs no migration action', () => {
  assert.deepEqual(
    roadmapRebuildAction({ needs_rebuild: false, replacement_roadmap_id: null }),
    { kind: 'none' },
  )
})

// ---- adaptive learning: catalog -> wizard options ---------------------------
const catalog = {
  books: [
    {
      book_id: 'riazi_12', book: 'ریاضی ۳', subject: 'ریاضی', grade: '12',
      grade_label: 'دوازدهم', publisher: null, is_official: true,
      chapters: [{ chapter_id: '4', title: 'مشتق' }, { chapter_id: '5', title: 'کاربرد مشتق' }],
    },
    {
      book_id: 'shimi_10', book: 'شیمی ۱', subject: 'شیمی', grade: '10', grade_label: 'دهم',
      publisher: null, is_official: true, chapters: [],
    },
  ],
}

/** The official textbook and the گاج کمک‌درسی guide share a title and grade. */
const collidingCatalog = {
  books: [
    {
      book_id: 'farsi_11', book: 'فارسی ۲', subject: 'فارسی', grade: '11', grade_label: 'یازدهم',
      publisher: null, is_official: true, chapters: [{ chapter_id: '1', title: 'نیکی' }],
    },
    {
      book_id: 'adabiat_11', book: 'فارسی ۲', subject: 'فارسی', grade: '11', grade_label: 'یازدهم',
      publisher: 'گاج (فرمول بیست)', is_official: false,
      chapters: [{ chapter_id: '1', title: 'لطف خدا' }],
    },
  ],
}

check('maps catalog books to select options with grade label', () => {
  const options = mapCatalogToBookOptions(catalog)
  assert.deepEqual(options, [
    { value: 'riazi_12', label: 'ریاضی ۳ (دوازدهم)' },
    { value: 'shimi_10', label: 'شیمی ۱ (دهم)' },
  ])
})

check('books sharing a title and grade are told apart by publisher', () => {
  assert.deepEqual(mapCatalogToBookOptions(collidingCatalog), [
    { value: 'farsi_11', label: 'فارسی ۲ (یازدهم) — کتاب درسی' },
    { value: 'adabiat_11', label: 'فارسی ۲ (یازدهم) — گاج (فرمول بیست)' },
  ])
})

check('chapters for a book with verified structure', () => {
  const chapters = chaptersForBook(catalog, 'riazi_12')
  assert.deepEqual(chapters, [
    { value: '4', label: 'مشتق' },
    { value: '5', label: 'کاربرد مشتق' },
  ])
})

check('chapters for a book with no verified structure is empty, not invented', () => {
  assert.deepEqual(chaptersForBook(catalog, 'shimi_10'), [])
})

// ---- adaptive learning: generation job status --------------------------------
check('maps each job status to a Persian message', () => {
  assert.equal(jobStatusMessage({ status: 'queued' }), 'در صف تولید محتوا…')
  assert.equal(jobStatusMessage({ status: 'succeeded' }), 'آماده شد')
  assert.equal(jobStatusMessage({ status: 'failed' }), 'ساخت محتوا ناموفق بود')
  assert.equal(
    jobStatusMessage({ status: 'failed', error_code: 'QUEUE_UNAVAILABLE' }),
    'سرویس تولید محتوا در دسترس نیست. چند لحظه دیگر دوباره تلاش کن.',
  )
})

check('maps planner output failures to one learner-safe message', () => {
  const message = 'پاسخ سرویس هوش مصنوعی کامل نبود. چند لحظه دیگر دوباره تلاش کن.'
  assert.equal(jobStatusMessage({
    status: 'failed', error_code: 'LLM_EMPTY_RESPONSE',
  }), message)
  assert.equal(jobStatusMessage({
    status: 'failed', error_code: 'LLM_INVALID_JSON',
  }), message)
})

check('only succeeded/failed are terminal', () => {
  assert.equal(isJobTerminal({ status: 'succeeded' }), true)
  assert.equal(isJobTerminal({ status: 'failed' }), true)
  assert.equal(isJobTerminal({ status: 'generating' }), false)
})

// ---- adaptive learning: diagnostic + roadmap preview --------------------------
check('diagnostic progress label uses Persian digits', () => {
  assert.equal(diagnosticProgressLabel(2, 5), 'سؤال ۲ از ۵')
})

check('maps roadmap nodes to sorted preview rows', () => {
  const rows = mapNodesToPreviewRows([
    {
      id: 'n2', node_key: 'practice', order: 2, skill_ids: ['s1'],
      learning_objective: 'تمرین مشتق', node_type: 'practice', estimated_minutes: 15,
      prerequisites: ['n1'], mastery_target: 70, status: 'locked',
    },
    {
      id: 'n1', node_key: 'learn', order: 1, skill_ids: ['s1'],
      learning_objective: 'فهم مشتق', node_type: 'learn', estimated_minutes: 20,
      prerequisites: [], mastery_target: 70, status: 'ready',
    },
  ])
  assert.equal(rows[0].id, 'n1')
  assert.equal(rows[0].typeLabel, 'آموزش')
  assert.equal(rows[0].minutesLabel, '۲۰ دقیقه')
  assert.equal(rows[1].prerequisiteCount, 1)
})

check('formats total minutes with Persian digits', () => {
  assert.equal(totalMinutesLabel(45), '۴۵ دقیقه')
})

// ---- adaptive learning: lesson stage source disclosure ------------------------
const sourcePack = [
  { chunk_id: 'c1', book: 'ریاضی ۳', chapter: '4', page_start: 65, page_end: 70 },
  { chunk_id: 'c2', book: 'ریاضی ۳', chapter: '4', page_start: 71, page_end: null },
]

check('resolves a stage\'s cited chunks from the source pack', () => {
  const sources = sourcesForStage({ source_chunk_ids: ['c1'] }, sourcePack)
  assert.equal(sources.length, 1)
  assert.equal(sources[0].chunk_id, 'c1')
})

check('formats a source citation with book, chapter, and page range', () => {
  assert.equal(sourceCitationLabel(sourcePack[0]), 'ریاضی ۳، فصل ۴، صفحهٔ ۶۵ تا ۷۰')
})

check('formats a single-page citation without a range', () => {
  assert.equal(sourceCitationLabel(sourcePack[1]), 'ریاضی ۳، فصل ۴، صفحهٔ ۷۱')
})

check('maps stage kinds to Persian labels', () => {
  assert.equal(stageKindLabel('remedial'), 'مرور جبرانی')
  assert.equal(stageKindLabel('unknown_kind'), 'unknown_kind')
})

// ---- adaptive learning: adaptation proposal diff -------------------------------
const operations = [
  {
    id: 'op1', type: 'add_node' as const, reason: 'تسلط پایین است.', time_delta_minutes: 15,
    skill_id: 's1', node_id: null, before_node_id: 'n1',
    node: { learning_objective: 'جبران پیش‌نیاز' }, new_order: null, delta_minutes: null,
  },
  {
    id: 'op2', type: 'remove_node' as const, reason: 'تسلط بالا.', time_delta_minutes: -10,
    skill_id: 's2', node_id: 'n3', before_node_id: null, node: null, new_order: null,
    delta_minutes: null,
  },
]

check('maps operations to rows with signed Persian-digit time deltas', () => {
  const rows = mapOperationsToRows(operations)
  assert.equal(rows[0].typeLabel, 'افزودن گام')
  assert.equal(rows[0].title, 'جبران پیش‌نیاز')
  assert.equal(rows[0].deltaLabel, '+۱۵ دقیقه')
  assert.equal(rows[1].deltaLabel, '−۱۰ دقیقه')
})

check('sums only the selected operations into the after-total', () => {
  assert.equal(totalMinutesAfterSelection(60, operations, new Set(['op1'])), 75)
  assert.equal(totalMinutesAfterSelection(60, operations, new Set(['op1', 'op2'])), 65)
  assert.equal(totalMinutesAfterSelection(60, operations, new Set()), 60)
})

// ---- adaptive learning: current-node selection + bookmark state ---------------
function roadmapNode(overrides: Partial<Parameters<typeof mapNodesToPreviewRows>[0][number]>) {
  return {
    id: 'x', node_key: 'x', order: 1, skill_ids: [], learning_objective: 'x',
    node_type: 'learn' as const, estimated_minutes: 10, prerequisites: [], mastery_target: 70,
    status: 'ready' as const, ...overrides,
  }
}

check('current node is the first not-completed node, in order', () => {
  const nodes = [
    roadmapNode({ id: 'n1', order: 1, status: 'completed' }),
    roadmapNode({ id: 'n2', order: 2, status: 'in_progress' }),
    roadmapNode({ id: 'n3', order: 3, status: 'locked' }),
  ]
  assert.equal(currentNode(nodes)?.id, 'n2')
})

check('current node falls back to the first node (by order) when all are completed', () => {
  const nodes = [
    roadmapNode({ id: 'n1', order: 1, status: 'completed' }),
    roadmapNode({ id: 'n2', order: 2, status: 'completed' }),
  ]
  assert.equal(currentNode(nodes)?.id, 'n1')
})

check('current node is null for an empty roadmap', () => {
  assert.equal(currentNode([]), null)
})

check('collapses node statuses to the 4 bookmark states', () => {
  assert.equal(nodeStatusToBookmarkState('ready'), 'locked')
  assert.equal(nodeStatusToBookmarkState('in_progress'), 'active')
  assert.equal(nodeStatusToBookmarkState('completed'), 'complete')
  assert.equal(nodeStatusToBookmarkState('needs_review'), 'review')
})

// ---- tutor history: session -> row -------------------------------------------
const session = (over: Partial<Parameters<typeof toHistoryRow>[0]> = {}) => ({
  id: 's1', subject: 'شیمی', subject_en: 'chemistry', title: 'بنزن چیست؟',
  created_at: '2026-09-01T09:00:00', updated_at: '2026-09-01T09:05:00',
  message_count: 4, last_message_preview: 'بنزن یک حلقهٔ آروماتیک است',
  ...over,
})

check('history row falls back to a Persian placeholder title', () => {
  assert.equal(toHistoryRow(session({ title: null })).title, 'گفتگوی جدید')
  assert.equal(toHistoryRow(session()).title, 'بنزن چیست؟')
})

check('history row uses updated_at, falling back to created_at', () => {
  // updated_at is 09:05:00, created_at is 09:00:00 (both naive UTC)
  const now = new Date('2026-09-01T09:05:30Z')
  assert.equal(toHistoryRow(session(), now).when, 'اکنون')
  assert.equal(toHistoryRow(session({ updated_at: null }), now).when, '۵ دقیقه پیش')
  assert.equal(toHistoryRow(session({ updated_at: null, created_at: null })).when, '')
})

check('history preview drops markdown, citations and LaTeX delimiters', () => {
  const preview = (text: string) => toHistoryRow(session({ last_message_preview: text })).preview
  assert.equal(preview('### داده‌ها و خواسته\n* **داده‌ها**: فرمول'), 'داده‌ها و خواسته داده‌ها: فرمول')
  assert.equal(preview('حل $x^2 - 11x = -10$ با روش تجزیه [منبع 1].'), 'حل x^2 - 11x = -10 با روش تجزیه .')
  assert.equal(plainPreview('$\\cos^2 x$ و [منبع ۲، ۳]'), 'cos^2 x و ')
  assert.equal(toHistoryRow(session({ title: '**شیمی**' })).title, 'شیمی')
})

check('history row trims a long preview to one line', () => {
  const long = 'الف '.repeat(40)
  const row = toHistoryRow(session({ last_message_preview: long }))
  assert.ok(row.preview.length <= 61 && row.preview.endsWith('…'))
})

check('subject filter passes everything through when no subject is chosen', () => {
  const rows = [session(), session({ id: 's2', subject: 'ریاضی' })]
  assert.equal(filterBySubject(rows, null).length, 2)
  assert.deepEqual(filterBySubject(rows, 'ریاضی').map((r) => r.id), ['s2'])
})

// ---- billing: GET /billing/plans -> plan card copy ---------------------------
check('shows a rial price in toman with Persian digits and thousands separators', () => {
  assert.equal(formatToman(12500000), '۱,۲۵۰,۰۰۰ تومان')
})

check('discountPercent', () => {
  assert.equal(discountPercent(1_000_000, 750_000), 25)
  assert.equal(discountPercent(1_000_000, 990_000), 1)
  assert.equal(discountPercent(1_000_000, 1_000_000), null)
  assert.equal(discountPercent(0, 0), null)
})

check('formats a plan duration in days, empty for a non-purchasable 0-day plan', () => {
  assert.equal(planDurationLabel(30), '۳۰ روزه')
  assert.equal(planDurationLabel(0), '')
})

// ---- billing: GET /billing/plans -> the paywall sheet -------------------------
check('paywall features: only what the plan lists, unlimited vs capped kept apart, hit feature first', () => {
  const labels = { 'tutor.message': 'گفتگو با پاندرابات', 'roadmap.generate': 'ساخت نقشهٔ راه', 'daily_challenge': 'چالش روزانه' }
  const lines = planFeatureLines(
    { 'roadmap.generate': { daily: 3, monthly: 2000 }, 'tutor.message': { daily: null, monthly: null }, 'daily_challenge': {} },
    labels,
    'tutor.message',
  )
  assert.deepEqual(lines.map((l) => l.key), ['tutor.message', 'roadmap.generate', 'daily_challenge'])
  assert.equal(lines[0].detail, 'نامحدود')
  assert.equal(lines[1].detail, 'روزانه ۳، ماهانه ۲,۰۰۰')
  // An empty caps object is included-and-uncapped, not locked.
  assert.equal(lines[2].detail, 'نامحدود')
})

check('paywall features skip a key the backend sent no label for', () => {
  assert.deepEqual(planFeatureLines({ 'future.feature': { daily: 1 } }, {}), [])
})

check('monthly price restates only plans longer than a month', () => {
  assert.equal(planMonthlyPriceLabel({ price_rials: 900000, duration_days: 30 }), null)
  assert.equal(planMonthlyPriceLabel({ price_rials: 3000000, duration_days: 90 }), 'ماهی ۱۰۰,۰۰۰ تومان')
  // 8,100,000 rials a year is 66,575.3 toman a month: rounded to a clean figure
  assert.equal(planMonthlyPriceLabel({ price_rials: 8100000, duration_days: 365 }), 'ماهی ۶۶,۶۰۰ تومان')
})

check('saving badge compares per-day price with the dearest plan of the same features', () => {
  const caps = { 'tutor.message': { daily: null }, 'roadmap.generate': { daily: 3 } }
  const monthly = { price_rials: 1000000, duration_days: 30, limits: caps }
  // Same features, keys in another order: still the same product.
  const quarterly = { price_rials: 2400000, duration_days: 90, limits: { 'roadmap.generate': { daily: 3 }, 'tutor.message': { daily: null } } }
  assert.equal(planSavingLabel(quarterly, [monthly, quarterly]), '۲۰٪ صرفه‌جویی')
  assert.equal(planSavingLabel(monthly, [monthly, quarterly]), null)
  assert.equal(planSavingLabel(monthly, [monthly, { ...quarterly, price_rials: 3000000 }]), null)
  // A cheaper plan that includes less is not a saving.
  const lite = { price_rials: 300000, duration_days: 30, limits: { 'tutor.message': { daily: 10 } } }
  assert.equal(planSavingLabel(lite, [monthly, quarterly, lite]), null)
})

check('paywall offers only plans that lift the wall the learner hit', () => {
  const same = { key: 'same', limits: { 'tutor.message': { daily: 10 } } }
  const higher = { key: 'higher', limits: { 'tutor.message': { daily: 100 } } }
  const unlimited = { key: 'unlimited', limits: { 'tutor.message': { daily: null }, 'daily_challenge': {} } }
  const keys = (ps: { key: string }[]) => ps.map((p) => p.key)
  const plans = [same, higher, unlimited]
  // Spent quota: a plan with the same cap would change nothing.
  assert.deepEqual(
    keys(plansThatHelp(plans, { code: 'QUOTA_EXCEEDED', feature: 'tutor.message', scope: 'daily', limit: 10 })),
    ['higher', 'unlimited'],
  )
  // Out-of-plan feature: only plans that include it at all.
  assert.deepEqual(keys(plansThatHelp(plans, { code: 'PLAN_REQUIRED', feature: 'daily_challenge' })), ['unlimited'])
  assert.deepEqual(plansThatHelp(plans, { code: 'PLAN_REQUIRED', feature: 'roadmap.generate' }), [])
  // Nothing to go on: everything stays.
  assert.equal(plansThatHelp(plans, { code: 'QUOTA_EXCEEDED' }).length, 3)
})

// ---- billing: POST /billing/checkout -> the mock gateway round trip ----------
check('mock pay return URL matches what MockGateway.verify reads: result + ref query keys', () => {
  const callback = 'http://localhost:8000/api/app/billing/callback/mock'
  assert.equal(
    mockPayReturnUrl(callback, 'mock-abc123', 'ok'),
    'http://localhost:8000/api/app/billing/callback/mock?result=ok&ref=mock-abc123',
  )
  assert.equal(
    mockPayReturnUrl(callback, 'mock-abc123', 'cancel'),
    'http://localhost:8000/api/app/billing/callback/mock?result=cancel&ref=mock-abc123',
  )
})

check('mock pay return URL encodes a ref that needs it', () => {
  assert.equal(
    mockPayReturnUrl('http://localhost:8000/cb', 'mock abc/123', 'ok'),
    'http://localhost:8000/cb?result=ok&ref=mock%20abc%2F123',
  )
})

check('checkout amount formats the same way a plan price does', () => {
  assert.equal(formatToman(590000), '۵۹,۰۰۰ تومان')
})

// ---- billing: GET /billing/callback/{gateway} -> CallbackPage's ?status= -----
check('payment callback copy: paid vs. failed vs. an unsettled/unknown status', () => {
  assert.equal(paymentCallbackCopy('paid').tone, 'success')
  assert.equal(paymentCallbackCopy('failed').tone, 'failure')
  // "pending" (a Zarinpal verify() transport failure — the charge may
  // already have gone through) and anything else must NOT read as a
  // decline; collapsing it into "failure" would tell an already-charged
  // learner to pay again.
  assert.equal(paymentCallbackCopy('pending').tone, 'pending')
  assert.equal(paymentCallbackCopy(null).tone, 'pending')
})

// ---- bamboo (pay-as-you-go) --------------------------------------------------
check('bamboo amounts use Persian digits and the name «بامبو»', () => {
  assert.equal(formatBamboo(50), '۵۰ بامبو')
  assert.equal(formatBamboo(1200), '۱,۲۰۰ بامبو')
})

check('a wall bamboo can pass names its price and the balance; one it cannot is null', () => {
  assert.equal(
    bambooOfferLine({ credit_price: 3, credit_balance: 1 }),
    'این کار ۳ بامبو است؛ موجودی شما ۱ بامبو.',
  )
  assert.equal(bambooOfferLine({ credit_price: null, credit_balance: 4 }), null)
  // A subscriber's 402 carries no bamboo fields at all.
  assert.equal(bambooOfferLine({}), null)
})

check('spendCheck says what one use will cost before it is spent', () => {
  const key = ROADMAP_GENERATE_FEATURE_KEY
  const f = (state: object) => ({ [key]: { locked: false, label_fa: 'ساخت نقشهٔ راه', ...state } })
  // Bamboo plan: price and balance, with whether the balance covers it.
  assert.deepEqual(
    spendCheck({ features: f({ credit_price: 5 }), credits: { balance: 12 } }, key),
    { kind: 'bamboo', price: 5, balance: 12, enough: true },
  )
  assert.deepEqual(
    spendCheck({ features: f({ credit_price: 5 }), credits: { balance: 3 } }, key),
    { kind: 'bamboo', price: 5, balance: 3, enough: false },
  )
  // No credits block at all reads as an empty balance, never as «enough».
  assert.deepEqual(
    spendCheck({ features: f({ credit_price: 5 }) }, key),
    { kind: 'bamboo', price: 5, balance: 0, enough: false },
  )
  // A locked feature still sold for bamboo is a bamboo spend, not a wall.
  assert.equal(spendCheck({ features: f({ locked: true, credit_price: 5 }), credits: { balance: 9 } }, key).kind, 'bamboo')
  // Legacy quota subscription: the plan pays; say how many are left (null = unlimited).
  assert.deepEqual(
    spendCheck({ features: f({ credit_price: null, monthly: { limit: 4, used: 1 }, daily: { limit: 2, used: 0 } }) }, key),
    { kind: 'quota', remaining: 2 },
  )
  assert.deepEqual(spendCheck({ features: f({ credit_price: null, monthly: { limit: 3, used: 5 } }) }, key), { kind: 'quota', remaining: 0 })
  assert.deepEqual(spendCheck({ features: f({ credit_price: null, monthly: { limit: null, used: 9 } }) }, key), { kind: 'quota', remaining: null })
  assert.deepEqual(spendCheck({ features: f({ credit_price: null }) }, key), { kind: 'quota', remaining: null })
  // Not in the plan and not sold for bamboo.
  assert.deepEqual(spendCheck({ features: f({ locked: true, credit_price: null }) }, key), { kind: 'locked' })
  // The read failed, or the backend does not know the feature.
  assert.deepEqual(spendCheck(null, key), { kind: 'unknown' })
  assert.deepEqual(spendCheck({ features: {} }, key), { kind: 'unknown' })
})

check('only packs that would get the learner past the wall are offered', () => {
  const packs = [{ id: 'a', credits: 1 }, { id: 'b', credits: 10 }]
  assert.deepEqual(packsThatHelp(packs, { credit_price: 3, credit_balance: 1 }).map((p) => p.id), ['b'])
  assert.deepEqual(packsThatHelp(packs, { credit_price: 3, credit_balance: 2 }).map((p) => p.id), ['a', 'b'])
  assert.deepEqual(packsThatHelp(packs, { credit_price: null }), [])
  assert.deepEqual(packsThatHelp(packs, {}), [])
})

check('a paid bamboo order says how much bamboo arrived', () => {
  const copy = paymentCallbackCopy('paid', 50)
  assert.equal(copy.tone, 'success')
  assert.equal(copy.body, '۵۰ بامبو به حساب شما اضافه شد.')
  assert.notEqual(paymentCallbackCopy('paid').body, copy.body)
})

check('a feature locked on the plan but sold for bamboo says so', () => {
  assert.equal(
    featureUsageLine({ locked: true, label_fa: 'یادگیری تطبیقی', credit_price: 3 }),
    'یادگیری تطبیقی: با ۳ بامبو',
  )
  assert.equal(
    featureUsageLine({ locked: true, label_fa: 'یادگیری تطبیقی', credit_price: null }),
    'یادگیری تطبیقی: در پلن شما نیست',
  )
  // Where bamboo cannot be bought (the store channels) a price is not advertised.
  assert.equal(
    featureUsageLine({ locked: true, label_fa: 'یادگیری تطبیقی', credit_price: 3 }, false),
    'یادگیری تطبیقی: در پلن شما نیست',
  )
})

check('upgrade sheet body: bamboo message only when bamboo is on sale, else the plan text', () => {
  const wall = { code: 'PLAN_REQUIRED', message: 'با ۳ بامبو استفاده کن.', plan_message: 'پلن خود را ارتقا دهید.' }
  assert.equal(upgradeSheetCopy(wall, true).body, 'با ۳ بامبو استفاده کن.')
  assert.equal(upgradeSheetCopy(wall, false).body, 'پلن خود را ارتقا دهید.')
  assert.equal(upgradeSheetCopy(wall).body, 'پلن خود را ارتقا دهید.')
  assert.equal(upgradeSheetCopy({ code: 'PLAN_REQUIRED', message: 'متن.' }, false).body, 'متن.')
})

// ---- billing: GET /billing/me -> profile row + upgrade sheet -----------------
check('feature usage line: locked, unlimited, and metered never collapse into the same text', () => {
  assert.equal(
    featureUsageLine({ locked: true, label_fa: 'گفتگو با پاندرابات' }),
    'گفتگو با پاندرابات: در پلن شما نیست',
  )
  assert.equal(
    featureUsageLine({ locked: false, label_fa: 'گفتگو با پاندرابات', daily: { limit: null, used: 4 } }),
    'گفتگو با پاندرابات: امروز: نامحدود',
  )
  assert.equal(
    featureUsageLine({
      locked: false, label_fa: 'گفتگو با پاندرابات',
      daily: { limit: 10, used: 3 }, monthly: { limit: 150, used: 40 },
    }),
    'گفتگو با پاندرابات: امروز ۳ از ۱۰، این ماه ۴۰ از ۱۵۰',
  )
})

check('feature usage line is empty for a feature key the response never carried', () => {
  assert.equal(featureUsageLine(undefined), '')
})

check('plan expiry formats a subscription end date; null (free/no subscription) is null', () => {
  assert.equal(planExpiryLabel(null), null)
  // 2026-10-15 UTC falls in Mehr on the Persian calendar (Tehran time).
  assert.ok(planExpiryLabel('2026-10-15T00:00:00')?.includes('مهر'))
})

check('resets-at labels a same-day reset as "امروز ساعت"', () => {
  const now = new Date('2026-09-23T05:00:00Z') // 08:30 Tehran
  const label = resetsAtLabel('2026-09-23T15:00:00', now) // 18:30 Tehran, same Tehran day
  assert.ok(label?.startsWith('امروز ساعت'))
})

check('resets-at returns null when the detail carries none (PLAN_REQUIRED never does)', () => {
  assert.equal(resetsAtLabel(null), null)
  assert.equal(resetsAtLabel(undefined), null)
})

check('upgrade sheet title branches on PLAN_REQUIRED vs QUOTA_EXCEEDED, body is always the backend message', () => {
  assert.deepEqual(
    upgradeSheetCopy({ code: 'PLAN_REQUIRED', message: 'در پلن فعلی شما نیست.' }),
    { title: 'این قابلیت در پلن شما نیست', body: 'در پلن فعلی شما نیست.' },
  )
  assert.deepEqual(
    upgradeSheetCopy({ code: 'QUOTA_EXCEEDED', message: 'سهمیهٔ امروز تمام شد.' }),
    { title: 'سهمیه تمام شد', body: 'سهمیهٔ امروز تمام شد.' },
  )
  // Out of bamboo is the same 402 code with scope `credits`: no quota there.
  assert.equal(
    upgradeSheetCopy({ code: 'QUOTA_EXCEEDED', scope: 'credits', message: 'بامبوی شما کافی نیست.' }).title,
    'بامبو تمام شد',
  )
})

check('store payment copy names the store the app was installed from', () => {
  assert.deepEqual(storePaymentCopy('myket'), {
    button: 'پرداخت با مایکت',
    hint: 'صفحهٔ پرداخت مایکت باز می‌شود؛ بعد از خرید به همین‌جا برمی‌گردید.',
  })
  assert.deepEqual(storePaymentCopy('bazaar'), {
    button: 'پرداخت با کافه‌بازار',
    hint: 'صفحهٔ پرداخت بازار باز می‌شود؛ بعد از خرید به همین‌جا برمی‌گردید.',
  })
})

// ---- final exam bank ---------------------------------------------------------
const feAttempt = (over: Record<string, unknown> = {}) => ({
  id: 'a1', mode: 'exam', examId: 'e1', titleFa: 'شیمی ۳', sessionLabel: 'خرداد ۱۴۰۳',
  subject: 'chemistry', chapter: null, durationMinutes: 120,
  startedAt: '2026-10-06T08:00:00', finishedAt: null, gradedAt: null,
  totalScore: 0, maxTotal: 2.5,
  questions: [
    { id: 'q1', label: '1', bodyMd: 'x', figures: [], maxScore: 1.25, revealed: true, selfScore: 0.75, answer: null },
    { id: 'q2', label: '2', bodyMd: 'y', figures: [], maxScore: 1.25, revealed: false, selfScore: null, answer: null },
  ],
  ...over,
}) as unknown as Parameters<typeof attemptProgress>[0]

check('final exam: score steps are quarter points from 0 to max', () => {
  assert.deepEqual(scoreSteps(1.25), [0, 0.25, 0.5, 0.75, 1, 1.25])
  assert.deepEqual(scoreSteps(0), [0])
})

check('final exam: formatScore drops trailing zeros', () => {
  assert.equal(formatScore(2), '2')
  assert.equal(formatScore(1.75), '1.75')
  assert.equal(formatScore(0.5), '0.5')
})

check('final exam: progress counts revealed and scored questions', () => {
  assert.deepEqual(attemptProgress(feAttempt()), { revealed: 1, scored: 1, total: 2, allScored: false })
})

check('final exam: progress ignores questions under review', () => {
  const a = feAttempt()
  const withHidden = { ...a, questions: [...a.questions, { ...a.questions[0], id: 'hid', underReview: true, revealed: false, selfScore: null }] }
  assert.deepEqual(attemptProgress(withHidden), { revealed: 1, scored: 1, total: 2, allScored: false })
})

check('final exam: answers open after finish in exam mode, always in chapter mode', () => {
  assert.equal(canReveal(feAttempt()), false)
  assert.equal(canReveal(feAttempt({ finishedAt: '2026-10-06T09:00:00' })), true)
  assert.equal(canReveal(feAttempt({ mode: 'chapter' })), true)
})

check('final exam: card badge', () => {
  const e = { isFree: false, locked: true, isFreePick: false } as Parameters<typeof examBadge>[0]
  assert.equal(examBadge(e), 'locked')
  assert.equal(examBadge({ ...e, locked: false }), 'open')
  assert.equal(examBadge({ ...e, isFree: true, locked: false }), 'free')
})

check('final exam: the page starts on the learner\'s own رشته', () => {
  assert.equal(trackOfField('ریاضی و فیزیک'), 'riazi')
  assert.equal(trackOfField('علوم تجربی'), 'tajrobi')
  assert.equal(trackOfField('علوم انسانی'), 'ensani')
  assert.equal(trackOfField(null), null)
  assert.equal(trackOfField('هنر'), null)
})

check('final exam: two exams of one session are told apart by رشته', () => {
  const a = { id: 'a', sessionLabel: 'خرداد ۱۴۰۳', tracks: ['riazi'] }
  const b = { id: 'b', sessionLabel: 'خرداد ۱۴۰۳', tracks: ['riazi', 'tajrobi'] }
  const c = { id: 'c', sessionLabel: 'خرداد ۱۴۰۲', tracks: ['riazi'] }
  assert.equal(trackSuffix(a, [a, b, c]), 'ریاضی')
  assert.equal(trackSuffix(b, [a, b, c]), 'ریاضی و تجربی')
  assert.equal(trackSuffix(c, [a, b, c]), '')
})

// Review Focus 2: SQLite returns naive UTC; reading it as local time would put
// the countdown 3½ hours off for a learner in Tehran.
check('final exam: a server time without a zone is UTC', () => {
  assert.equal(parseServerTime('2026-10-06T08:00:00'), Date.UTC(2026, 9, 6, 8, 0, 0))
  assert.equal(parseServerTime('2026-10-06T08:00:00.123456'), Date.UTC(2026, 9, 6, 8, 0, 0, 123))
  assert.equal(parseServerTime('2026-10-06T08:00:00Z'), Date.UTC(2026, 9, 6, 8, 0, 0))
  assert.equal(parseServerTime('2026-10-06T11:30:00+03:30'), Date.UTC(2026, 9, 6, 8, 0, 0))
})

check('final exam: three-way grades and exact half scores', () => {
  assert.equal(gradeScore('half', 1.25), 0.625)
  assert.equal(gradeScore('full', 1.25), 1.25)
  assert.equal(gradeScore('zero', 1.25), 0)
  assert.equal(faScore(0.625), '۰٫۶۲۵')
  assert.equal(faScore(14.5), '۱۴٫۵')
  assert.equal(formatScore(1.875), '1.875')
})

check('final exam: mistakes and the first ungraded question', () => {
  const a = feAttempt({
    questions: [
      { id: 'q1', label: '1', bodyMd: 'x', figures: [], maxScore: 1, revealed: true, selfScore: 1, selfGrade: 'full', answer: null, underReview: false },
      { id: 'q2', label: '2', bodyMd: 'y', figures: [], maxScore: 1, revealed: true, selfScore: 0, selfGrade: 'zero', answer: null, underReview: false },
      { id: 'q3', label: '3', bodyMd: '', figures: [], maxScore: 1, revealed: false, selfScore: null, selfGrade: null, answer: null, underReview: true },
      { id: 'q4', label: '4', bodyMd: 'z', figures: [], maxScore: 1, revealed: true, selfScore: null, selfGrade: null, answer: null, underReview: false },
    ],
  })
  assert.deepEqual(mistakesOf(a).map((q) => q.id), ['q2'])
  assert.equal(firstUngraded(a), 3)   // the hidden q3 is never «ungraded»
})

check('final exam: the clock ticks from the server figure and stops when paused', () => {
  assert.equal(clockNow(600, 1_000, 31_000, false), 570)
  assert.equal(clockNow(600, 1_000, 31_000, true), 600)
  assert.equal(clockNow(10, 0, 60_000, false), 0)
  assert.equal(minutesFa(61), '۲ دقیقه')
})

check('final exam: catalog tags and the free chip', () => {
  const e = { id: 'e1', sessionLabel: 'خرداد ۱۴۰۳', year: 1403, durationMinutes: 90, totalScore: 20, questionCount: 18, isFree: false, isFreePick: false, locked: true, tracks: [], lastAttempt: null } as unknown as Parameters<typeof examTag>[0]
  assert.equal(examTag(e, { canPickFree: true }), 'claim')
  assert.equal(examTag(e, { canPickFree: false }), 'locked')
  const progress = { ...e, lastAttempt: { id: 'a', totalScore: 0, gradedAt: null, finishedAt: null, status: 'in_progress', remainingSeconds: 60, flagCount: 0, maxTotal: 20, unreviewedMistakes: 0 } } as typeof e
  assert.equal(examTag(progress, { canPickFree: false }), 'progress')
  const graded = { ...e, lastAttempt: { ...progress.lastAttempt!, status: 'graded', gradedAt: '2026-10-28T08:00:00', totalScore: 14.5 } } as typeof e
  assert.equal(examTagLabel(examTag(graded, { canPickFree: false }), graded), '۱۴٫۵ از ۲۰')
  assert.equal(freeChip({ canPickFree: true, freePickExamId: null, chaptersLocked: true }), '۱ رایگان داری')
  assert.equal(freeChip({ canPickFree: false, freePickExamId: 'e1', chaptersLocked: true }), 'رایگانت استفاده شد')
  assert.equal(freeChip({ canPickFree: false, freePickExamId: null, chaptersLocked: false }), null)
})

check('final exam: attempt lines', () => {
  assert.equal(attemptLine({ status: 'in_progress', remainingSeconds: 42 * 60, flagCount: 2, unreviewedMistakes: 0 }), '۴۲ دقیقه وقت مونده · ۲ سؤال علامت‌دار')
  assert.equal(attemptLine({ status: 'graded', remainingSeconds: 0, flagCount: 0, unreviewedMistakes: 3 }), '۳ اشتباه مرورنشده')
  assert.equal(questionPreview('**عَيِّنِ** <u>الكلمة</u>  $x$', 80), 'عَيِّنِ الكلمة x')
})

check('subject glyphs: code, label and titled label all find the same icon', () => {
  assert.equal(subjectGlyph('physics'), 'physics')
  assert.equal(subjectGlyph('فیزیک'), 'physics')
  assert.equal(subjectGlyph('فیزیک ۳'), 'physics')
  assert.equal(subjectGlyph('زیست‌شناسی ۲'), 'biology')
  assert.equal(subjectGlyph('دین و زندگی ۱'), 'religion')
  assert.equal(subjectGlyph('تاریخ'), 'humanities_history')
  assert.equal(subjectGlyph('نامعلوم'), 'subject_default')
  assert.equal(subjectGlyph(null), 'subject_default')
  // every subject in ai/config/subjects.py has a drawn glyph
  for (const code of ['arabic', 'art', 'biology', 'calculus', 'chemistry', 'cultural_analysis', 'defense', 'discrete_math', 'economics', 'english', 'entrepreneurship', 'family_life', 'farsi', 'geography', 'geology', 'geometry', 'health', 'history', 'human_environment', 'humanities_history', 'lab', 'literary_sciences', 'logic', 'math', 'math_statistics', 'media_literacy', 'philosophy', 'physics', 'psychology', 'religion', 'social_identity', 'sociology', 'statistics_probability', 'writing']) {
    assert.ok(code in SUBJECT_GLYPHS, code)
  }
})

check('final exam: countdown and clock', () => {
  const start = '2026-10-06T08:00:00'
  assert.equal(remainingSeconds(start, 120, Date.UTC(2026, 9, 6, 9, 59, 30)), 30)
  assert.equal(remainingSeconds(start, 120, Date.UTC(2026, 9, 6, 11, 0, 0)), 0)
  assert.equal(formatClock(30), '00:30')
  assert.equal(formatClock(3725), '1:02:05')
})

check('final exam: textbook ref label and track guard', () => {
  assert.equal(refLabel({ book: 'شیمی ۳', grade: 12, chapter: 2, page: 40 }), 'شیمی ۳، فصل ۲، ص ۴۰')
  assert.equal(refLabel({ book: 'شیمی ۳', grade: 12, chapter: null, page: 7 }), 'شیمی ۳، ص ۷')
  assert.equal(isTrack('tajrobi'), true)
  assert.equal(isTrack('art'), false)
})

check('final exam: badge shows the free pick', () => {
  const base = { isFree: false, locked: false, isFreePick: false } as Parameters<typeof examBadge>[0]
  assert.equal(examBadge({ ...base, isFreePick: true }), 'pick')
  assert.equal(examBadge({ ...base, isFree: true }), 'free')
  assert.equal(examBadge({ ...base, locked: true }), 'locked')
})

check('final exam: report reasons are labelled in Persian', () => {
  assert.deepEqual(Object.keys(REPORT_REASON_LABELS), ['text', 'answer', 'score', 'figure', 'other'])
  assert.equal(REPORT_REASON_LABELS.answer, 'پاسخ رسمی اشتباه است')
})

check('a store pack counts as credited only once the balance grew', () => {
  assert.equal(bambooArrived(10, { credits: { balance: 60 } }), true)
  assert.equal(bambooArrived(10, { credits: { balance: 10 } }), false)
  assert.equal(bambooArrived(0, {}), false)
})

check('the plan card says how many questions are left, not used/limit', () => {
  const f = (daily: { limit: number | null; used: number }, extra = {}) =>
    tutorAllowanceLine({ locked: false, label_fa: 'x', daily, ...extra })
  assert.equal(f({ limit: 10, used: 3 }), 'امروز ۷ سؤال دیگر از پاندرابات می‌توانی بپرسی.')
  assert.equal(f({ limit: null, used: 3 }), 'سؤال از پاندرابات: نامحدود')
  assert.equal(f({ limit: 10, used: 10 }, { credit_price: 1 }),
    'سؤال‌های امروزت تمام شد؛ فردا دوباره می‌توانی بپرسی، یا با بامبو ادامه بده.')
  assert.equal(f({ limit: 10, used: 2 }, { monthly: { limit: 150, used: 150 } }), 'سؤال‌های این ماهت تمام شد.')
})

check('paywall rows compare a plan with what the learner has now', () => {
  assert.equal(currentCapLabel({ locked: true, label_fa: 'x' }), 'الان: ندارد')
  assert.equal(currentCapLabel({ locked: false, label_fa: 'x', daily: { limit: 10, used: 0 } }), 'الان: روزانه ۱۰')
  assert.equal(currentCapLabel({ locked: false, label_fa: 'x', daily: { limit: null, used: 0 } }), null)
})

check('packs say what a bamboo buys and which pack is the best value', () => {
  assert.deepEqual(bambooUseLines({
    'roadmap.generate': { locked: false, label_fa: 'ساخت نقشهٔ راه', credit_price: 5 },
    'tutor.message': { locked: false, label_fa: 'گفتگو با پاندرابات', credit_price: 1 },
    'adaptive.generate': { locked: true, label_fa: 'تطبیقی', credit_price: null },
  }).map((l) => l.text), ['گفتگو با پاندرابات: ۱ بامبو', 'ساخت نقشهٔ راه: ۵ بامبو'])
  assert.equal(packUnitPriceLabel({ price_rials: 900000, credits: 100 }), 'هر بامبو ۹۰۰ تومان')
  const packs = [{ id: 'a', price_rials: 500000, credits: 20 }, { id: 'b', price_rials: 900000, credits: 100 }]
  assert.equal(bestValuePackId(packs), 'b')
  assert.equal(bestValuePackId(packs.slice(0, 1)), null)
})

check("the new-chat picker puts the learner's field first, in study order", () => {
  const subjects = ['chemistry', 'farsi', 'defense', 'arabic'].map((id) => ({ subject_en: id }))
  const { mine, rest } = splitSubjectsByField(subjects, 'علوم انسانی')
  assert.deepEqual(mine.map((s) => s.subject_en), ['farsi', 'arabic'])
  assert.deepEqual(rest.map((s) => s.subject_en), ['chemistry', 'defense'])
  assert.deepEqual(splitSubjectsByField(subjects, null).mine, [])
})

const seedPlan = (key: string, price_rials: number, duration_days: number, period_credits: number, is_featured = false) =>
  ({ id: key, key, title_fa: key, price_rials, duration_days, limits: {}, period_credits, is_featured })
const SEED_PLANS = [
  seedPlan('starter_1m', 2240000, 30, 150),
  seedPlan('pro_1m', 4490000, 30, 400, true),
  seedPlan('max_1m', 9080000, 30, 900),
  seedPlan('starter_6m', 10750000, 180, 900),
  seedPlan('pro_6m', 20200000, 180, 2400, true),
  seedPlan('max_6m', 38150000, 180, 5400),
]
const [S1, P1, M1, S6, P6, M6] = SEED_PLANS

check('bamboo plans split by period and keep their tier and monthly figures', () => {
  const { monthly, sixMonth } = splitByPeriod(SEED_PLANS)
  assert.deepEqual(monthly.map((p) => p.key), ['starter_1m', 'pro_1m', 'max_1m'])
  assert.deepEqual(sixMonth.map((p) => p.key), ['starter_6m', 'pro_6m', 'max_6m'])
  assert.equal(planTier(P6), 'pro')
  assert.equal(planTier(S1), 'starter')
  assert.equal(planTier({ ...S1, key: 'custom' }), 'custom')
  assert.equal(monthlyRials(P6), 3366667)
  assert.equal(monthlyRials(S1), 2240000)
  assert.equal(bambooPerMonth(M6), 900)
  assert.equal(bambooPerMonth(S1), 150)
  assert.equal(bambooPerMonth({ ...S1, period_credits: null }), null)
  assert.equal(bambooPerMonth({ ...S1, period_credits: undefined }), null)
})

check('honest discount compares a six-month plan with six months of its own tier', () => {
  const { monthly } = splitByPeriod(SEED_PLANS)
  assert.deepEqual(honestDiscount(S6, monthly), { percent: 20, strikeRials: 13440000 })
  assert.deepEqual(honestDiscount(P6, monthly), { percent: 25, strikeRials: 26940000 })
  assert.deepEqual(honestDiscount(M6, monthly), { percent: 30, strikeRials: 54480000 })
  assert.equal(honestDiscount({ ...S6, key: 'other_6m' }, monthly), null)
  assert.equal(honestDiscount({ ...S6, price_rials: 13440000 }, monthly), null)
  assert.equal(honestDiscount(S6, []), null)
})

check('a purchase that ends a current paid plan early asks first', () => {
  const now = new Date('2026-10-19T12:00:00Z')
  const paid = (key: string) => ({ key, ends_at: '2026-11-10T00:00:00' })
  // A different tier or length ends the paid one, whatever its bamboo.
  assert.equal(replacesPaidPlan(M1, paid('pro_6m'), now), true)
  assert.equal(replacesPaidPlan(S1, paid('pro_6m'), now), true)
  // A legacy (quota) plan is paid for too.
  assert.equal(replacesPaidPlan(P1, paid('pro-1m'), now), true)
  // The same plan again is a renewal: it adds time, ends nothing.
  assert.equal(replacesPaidPlan(S1, paid('starter_1m'), now), false)
  // The free plan never expires, and has nothing paid to lose.
  assert.equal(replacesPaidPlan(P1, { key: 'free', ends_at: null }, now), false)
  assert.equal(replacesPaidPlan(P1, { key: null, ends_at: null }, now), false)
  // A plan that already ran out is not cut short.
  assert.equal(replacesPaidPlan(P1, { key: 'pro_6m', ends_at: '2026-10-19T11:00:00' }, now), false)
})

check('bamboo plan cards list their gates without «نامحدود»', () => {
  // The six gates `seed_bamboo_plans._gates` writes, each an empty caps object.
  const gates = ['tutor.message', 'tutor.image_read', 'roadmap.generate', 'roadmap.node', 'adaptive.generate', 'daily_challenge']
  const labels = Object.fromEntries(gates.map((k) => [k, `برچسب ${k}`]))
  for (const seeded of SEED_PLANS) {
    const plan = { ...seeded, limits: Object.fromEntries(gates.map((k) => [k, {}])) }
    const lines = planFeatureLines(plan.limits, labels, 'tutor.message', { bamboo: true })
    assert.equal(lines.length, gates.length)
    for (const l of lines) {
      assert.ok(!`${l.label} ${l.detail}`.includes('نامحدود'), `${plan.key} ${l.key}`)
      assert.equal(l.detail, '')
    }
  }
  // A cap a bamboo plan does set is still shown.
  const capped = planFeatureLines({ 'tutor.message': { daily: 5 } }, labels, undefined, { bamboo: true })
  assert.equal(capped[0].detail, 'روزانه ۵')
})

check('the plan card states no question allowance on a bamboo plan', () => {
  const features = { 'tutor.message': { locked: false, label_fa: 'x' } }
  assert.equal(planCardAllowanceLine({ plan: { key: 'pro_1m', title_fa: 'x', ends_at: '2026-11-10T00:00:00', period_credits: 400 }, features }), null)
  // The free plan in bamboo mode too.
  assert.equal(planCardAllowanceLine({ plan: { key: 'free', title_fa: 'x', ends_at: null, period_credits: 20 }, features }), null)
  // A legacy plan keeps its quota sentence.
  assert.equal(
    planCardAllowanceLine({
      plan: { key: 'pro-1m', title_fa: 'x', ends_at: '2026-11-10T00:00:00', period_credits: null },
      features: { 'tutor.message': { locked: false, label_fa: 'x', daily: { limit: 10, used: 3 } } },
    }),
    'امروز ۷ سؤال دیگر از پاندرابات می‌توانی بپرسی.',
  )
})

check('the bamboo wall and breakdown read in learner words', () => {
  assert.equal(
    creditsWallLine({ credit_price: 5, credit_balance: 2 }),
    'این کار ۵ بامبو است؛ موجودی شما ۲ بامبو.',
  )
  assert.deepEqual(bambooBreakdownLines({ balance: 20, free: 20 }), ['رایگان: ۲۰ بامبو'])
  const expires = '2026-10-15T00:00:00'
  assert.deepEqual(
    bambooBreakdownLines({ balance: 190, plan: { amount: 120, expires_at: expires }, free: 20, purchased: 50 }),
    [
      `بامبوی پلن: ۱۲۰ بامبو (تا ${planExpiryLabel(expires)})`,
      'رایگان: ۲۰ بامبو',
      'خریداری‌شده: ۵۰ بامبو',
    ],
  )
  assert.deepEqual(bambooBreakdownLines({ balance: 0, plan: null, free: 0, purchased: 0 }), [])
  assert.deepEqual(bambooBreakdownLines({ balance: 3 }), [])
})

check('the plans page restates bamboo in prices, lessons and tiers', () => {
  assert.equal(tomanAmount(4490000), '۴۴۹,۰۰۰')
  const features = {
    'tutor.message': { locked: false, label_fa: 'گفتگو', credit_price: 1 },
    'roadmap.node': { locked: false, label_fa: 'درس', credit_price: 5 },
    'tutor.image_read': { locked: false, label_fa: 'تصویر', credit_price: 2 },
    daily_challenge: { locked: true, label_fa: 'چالش روزانه', credit_price: null },
    'final_exam.open': { locked: true, label_fa: 'امتحان‌های نهایی', credit_price: null },
  }
  assert.deepEqual(bambooPrices(features).map((p) => [p.label, p.price]), [['گفتگو', 1], ['تصویر', 2], ['درس', 5]])
  assert.equal(planUnitPriceLabel({ price_rials: 4490000, period_credits: 400 }), 'هر بامبو ≈ ۱,۱۲۳ تومان')
  assert.equal(planUnitPriceLabel({ price_rials: 4490000, period_credits: null }), null)
  assert.equal(bambooWorthLabel(400, features), 'حدود ۸۰ درس')
  assert.equal(bambooWorthLabel(100, features, { messages: true }), 'حدود ۲۰ درس یا ۱۰۰ پیام')
  assert.equal(bambooWorthLabel(3, features), null)
  assert.equal(bambooWorthLabel(100, {}), null)

  const base = { 'tutor.message': {}, daily_challenge: {} }
  const starter = { limits: base }
  const pro = { limits: { ...base, 'final_exam.open': {} } }
  const labels = { 'tutor.message': 'گفتگو', daily_challenge: 'چالش روزانه', 'final_exam.open': 'امتحان‌های نهایی' }
  assert.deepEqual(planExtraLabels(pro, [starter, pro], labels), ['امتحان‌های نهایی'])
  assert.deepEqual(planExtraLabels(starter, [starter, pro], labels), [])
  assert.deepEqual(planUnlockLabels([starter, pro], features as never), ['چالش روزانه'])
  assert.deepEqual(planUnlockLabels([], features as never), [])

  const S = { price_rials: 2240000, period_credits: 150, is_featured: false }
  const P = { price_rials: 4490000, period_credits: 400, is_featured: true }
  assert.equal(crossSellPlan([S, P], [{ price_rials: 1700000, credits: 100 }]), P)
  assert.equal(crossSellPlan([S, P], [{ price_rials: 400000, credits: 100 }]), null)
  assert.equal(crossSellPlan([S, P], []), null)
  assert.equal(crossSellPlan([{ ...P, period_credits: null }], [{ price_rials: 1700000, credits: 100 }]), null)

  assert.equal(planPeriodLabel({ duration_days: 30 }), 'ماهانه')
  assert.equal(planPeriodLabel({ duration_days: 180 }), '۶ ماهه')
})

check('referral: ?ref= parsing, freshness window, labels and share text', () => {
  const DAY = 86_400_000
  assert.equal(parseReferralParam('?ref=ali7k2'), 'ALI7K2')
  assert.equal(parseReferralParam('?ref=<x>'), null)
  assert.equal(parseReferralParam(''), null)
  assert.equal(isReferralFresh(0, 29 * DAY), true)
  assert.equal(isReferralFresh(0, 31 * DAY), false)
  assert.equal(referralStatusLabel('pending', 0), 'هنوز سطح ۱')
  assert.equal(referralStatusLabel('activated', 30), 'سطح ۲ · +۳۰')
  assert.equal(referralStatusLabel('subscribed', 50), 'اشتراک خرید · +۵۰')
  assert.equal(referralStatusLabel('activated', 0), 'سطح ۲')
  assert.equal(referralStatusLabel('subscribed', 0), 'اشتراک خرید')
  const l = 'https://app.pandrabot.ir/?ref=ALI7K2'
  assert.equal(referralShareText(l).endsWith(l), true)
})

// ---- lesson formula box -------------------------------------------------------
check('formula box: Persian text with inline math stays RTL, with no raw «text» label', () => {
  const items = formulaBoxItems({ text: '1) $A = Z + N$ (A: عدد جرمی)\n2) شرط ناپایداری: $\\frac{N}{Z} \\ge 1.5$' })
  assert.equal(items.length, 1)
  const it = items[0]
  assert.equal(it.kind, 'text')
  if (it.kind !== 'text') return
  assert.equal(it.label, null)
  assert.equal(it.ltr, false)            // Latin «A» first must not flip the block LTR
  // one line per formula: a single newline becomes a hard break
  assert.equal(it.markdown, '1) $A = Z + N$ (A: عدد جرمی)  \n2) شرط ناپایداری: $\\frac{N}{Z} \\ge 1.5$')
})

check('formula box: bare LaTeX becomes display math; its variables are listed', () => {
  const items = formulaBoxItems({
    formula: '\\lim_{x \\to x_0^-} f(x) = l',
    defining_variables: [{ symbol: 'l', meaning: 'مقدار حد چپ تابع' }, { symbol: 'f(x)', meaning: 'ضابطه تابع' }],
    source_chunk_ids: ['c1'],
  })
  assert.deepEqual(items[0], { kind: 'text', label: 'فرمول', markdown: '$$\n\\lim_{x \\to x_0^-} f(x) = l\n$$', ltr: true })
  assert.deepEqual(items[1], { kind: 'vars', label: 'متغیرها', rows: [
    { symbol: '$l$', meaning: 'مقدار حد چپ تابع' },
    { symbol: '$f(x)$', meaning: 'ضابطه تابع' },
  ] })
  assert.equal(items.length, 2)          // internal ids never shown
})

check('formula box: a list of formulas is shown, not dropped', () => {
  const items = formulaBoxItems({ formulas: ['Moles = Volume / 22.4', 'بازده = عملی / نظری × ۱۰۰'] })
  assert.deepEqual(items, [
    { kind: 'text', label: null, markdown: 'Moles = Volume / 22.4', ltr: true },
    { kind: 'text', label: null, markdown: 'بازده = عملی / نظری × ۱۰۰', ltr: false },
  ])
})

check('formula box: a list of {formula, description} objects shows each pair', () => {
  const items = formulaBoxItems({ formulas: [
    { formula: '1 mol O₂ = 32 g O₂', description: 'رابطه جرم مولی' },
    { formula: '1 mol O₂ = 22.4 L O₂ (at STP)' },
  ] })
  assert.deepEqual(items, [
    { kind: 'text', label: null, markdown: '1 mol O₂ = 32 g O₂', ltr: true },
    { kind: 'text', label: null, markdown: 'رابطه جرم مولی', ltr: false },
    { kind: 'text', label: null, markdown: '1 mol O₂ = 22.4 L O₂ (at STP)', ltr: true },
  ])
})

check('formula box: a doubled backslash before a command is repaired (\\\\frac -> \\frac)', () => {
  const [it] = formulaBoxItems({ text: 'معکوس: $\\frac{d}{c} = \\\\frac{b}{a}$' })
  assert.equal(it.kind === 'text' && it.markdown, 'معکوس: $\\frac{d}{c} = \\frac{b}{a}$')
  // the production shape: `\\\frac` in JSON = backslash + form feed + «rac»
  const [eaten] = formulaBoxItems({ text: 'معکوس: $= \\' + '\f' + 'rac{b}{a}$' })
  assert.equal(eaten.kind === 'text' && eaten.markdown, 'معکوس: $= \\frac{b}{a}$')
})

check('formula box: unknown keys keep their value but never print the English key', () => {
  const items = formulaBoxItems({ hint: 'یادت باشد واحد را بنویسی', count: 3, extra: { a: 1 } })
  assert.deepEqual(items, [
    { kind: 'text', label: null, markdown: 'یادت باشد واحد را بنویسی', ltr: false },
    { kind: 'text', label: null, markdown: '3', ltr: true },
  ])
})

check('LaTeX commands eaten by JSON escapes come back (\\f, \\b, \\t, \\r)', () => {
  // `\frac` written unescaped in JSON arrives as form feed + «rac»
  assert.equal(repairLatexEscapes('$\\' + '\f' + 'rac{b}{a}$'), '$\\\\frac{b}{a}$')
  assert.equal(repairLatexEscapes('$\f' + 'rac{1}{2}$'), '$\\frac{1}{2}$')
  assert.equal(repairLatexEscapes('$\b' + 'eta$'), '$\\beta$')
  assert.equal(repairLatexEscapes('$2 \t' + 'imes 3$ و $x \t' + 'o 0$'), '$2 \\times 3$ و $x \\to 0$')
  assert.equal(repairLatexEscapes('$\r' + 'ho$'), '$\\rho$')
  // real whitespace is left alone
  assert.equal(repairLatexEscapes('خط اول\r\nخط دوم\tستون'), 'خط اول\r\nخط دوم\tستون')
})

console.log(`\napi-mapping check passed (${passed} assertions)`)
