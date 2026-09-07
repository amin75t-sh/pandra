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
import { toHistoryRow, filterBySubject } from '../src/pages/Tutor/historyMappers.ts'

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
  assert.equal(card.source, `شیمی ۳ · ${LEVEL_LABEL.beginner}`)
  assert.equal(card.progress, 0)
  assert.equal(card.state, 'active')
  assert.equal(card.fromChat, true)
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
    0,
  )
  assert.equal(step.n, 1)
  assert.equal(step.title, 'اسید چیست')
  assert.equal(step.meta, 'تعریف اسید')
  assert.equal(step.today, true) // first step flagged
})

check('pending node gets a "tap to open" hint', () => {
  const step = mapNodeToStep(
    {
      id: 'n2', node_key: 'n2', order: 2, header: 'باز چیست',
      description: '', learning_goal: '', prerequisites: [],
      estimated_difficulty: 'medium', content_types_to_retrieve: [], rag_task: null,
      completion_check: '', detail_status: 'pending',
    },
    1,
  )
  assert.equal(step.meta, 'برای دیدن درس این مرحله، بازش کن')
  assert.equal(step.today, undefined)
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
  assert.equal(sourceCitationLabel(sourcePack[0]), 'ریاضی ۳ · فصل ۴ · صفحهٔ ۶۵ تا ۷۰')
})

check('formats a single-page citation without a range', () => {
  assert.equal(sourceCitationLabel(sourcePack[1]), 'ریاضی ۳ · فصل ۴ · صفحهٔ ۷۱')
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

console.log(`\napi-mapping check passed (${passed} assertions)`)
