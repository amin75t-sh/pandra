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
} from '../src/shared/api/adaptiveLearningMappers.ts'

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

// ---- adaptive learning: catalog -> wizard options ---------------------------
const catalog = {
  books: [
    {
      book_id: 'riazi_12', book: 'ریاضی ۳', subject: 'ریاضی', grade: '12',
      grade_label: 'دوازدهم',
      chapters: [{ chapter_id: '4', title: 'مشتق' }, { chapter_id: '5', title: 'کاربرد مشتق' }],
    },
    { book_id: 'shimi_10', book: 'شیمی ۱', subject: 'شیمی', grade: '10', grade_label: 'دهم', chapters: [] },
  ],
}

check('maps catalog books to select options with grade label', () => {
  const options = mapCatalogToBookOptions(catalog)
  assert.deepEqual(options, [
    { value: 'riazi_12', label: 'ریاضی ۳ (دوازدهم)' },
    { value: 'shimi_10', label: 'شیمی ۱ (دهم)' },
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

console.log(`\napi-mapping check passed (${passed} assertions)`)
