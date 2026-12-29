import test from 'node:test'
import assert from 'node:assert/strict'
import { gradeChoices, latestChat, destination } from '../src/pages/Home/homeActions.ts'
import { initialCards, reduceCards } from '../src/pages/Tutor/teachingState.ts'

test('all grades show, only permitted grades can continue', () => {
  const options = gradeChoices({
    primary_grades: ['5'],
    grades: [5, 10, 11, 12].map((grade) => ({
      grade,
      label: String(grade),
      requires_field: grade >= 10,
      state: 'available' as const,
    })),
  })
  assert(gradeChoices({ primary_grades: [] }).every((item) => item.state === 'retry'))
  assert.equal(options.length, 12)
  assert.deepEqual(
    options.filter((x) => x.state === 'available').map((x) => x.grade),
    [5, 10, 11, 12],
  )
  assert.equal(options[4].requires_field, false)
  assert.equal(options[10].requires_field, true)
  assert.equal(
    gradeChoices({
      primary_grades: [],
      grades: [{ grade: 5, label: 'پنجم', state: 'retry', requires_field: false }],
    })[4].state,
    'retry',
  )
})

test('only private in-app return destinations are accepted', () => {
  assert.equal(destination('/app/quiz?roadmap=x'), '/app/quiz?roadmap=x')
  for (const v of ['https://outside.test', '//outside.test', '/app/home', '/app/../phone', null]) {
    assert.equal(destination(v), null)
  }
})

test('resume the newest nonempty chat only on demand', () => {
  assert.equal(
    latestChat([{ message_count: 0 }, { message_count: 2 }, { message_count: 1 }])?.message_count,
    2,
  )
  assert.equal(latestChat([]), null)
})

test('steps open independently by card id without a network action', () => {
  const cards = [
    { id: 'a', steps: [1, 2, 3] },
    { id: 'c', steps: [1, 2] },
  ]
  const first = initialCards(cards)
  assert.deepEqual(first, { a: 1 })
  const next = reduceCards(first, cards, { type: 'next', id: 'a' })
  assert.deepEqual(next, { a: 2 })
  assert.deepEqual(reduceCards(next, cards, { type: 'toggle', id: 'c' }), { a: 2, c: 1 })
  assert.deepEqual(reduceCards(next, cards, { type: 'all' }), { a: 3, c: 2 })
  assert.deepEqual(reduceCards(next, cards, { type: 'toggle', id: 'a' }), {})
})
