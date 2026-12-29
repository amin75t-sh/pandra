import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { initialCards, reduceCards } from '../src/pages/Tutor/teachingState.ts'

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
const ui = read('../src/pages/Tutor/components/TeachingCards.tsx')
const tutor = read('../src/pages/Tutor/TutorPage.tsx')

test('open_next_all_without_network transitions card state locally', () => {
  const cards = [
    { id: 'q1', steps: ['s1', 's2', 's3'] },
    { id: 'q3', steps: ['s1', 's2'] },
  ]
  const initial = initialCards(cards)
  assert.deepEqual(Object.entries(initial), [['q1', 1]])

  const stepped = reduceCards(initial, cards, { type: 'next', id: 'q1' })
  assert.deepEqual(stepped, { q1: 2 })

  const opened = reduceCards(stepped, cards, { type: 'toggle', id: 'q3' })
  assert.deepEqual(opened, { q1: 2, q3: 1 })

  const fullOne = reduceCards(opened, cards, { type: 'full', id: 'q3' })
  assert.deepEqual(fullOne, { q1: 2, q3: 2 })

  const all = reduceCards(initial, cards, { type: 'all' })
  assert.deepEqual(all, { q1: 3, q3: 2 })

  // Unknown card id is a safe no-op.
  assert.deepEqual(reduceCards(initial, cards, { type: 'next', id: 'missing' }), initial)
})

test('TeachingCards preserves focus refs, live correction price, grounding guard, and legacy fallback', () => {
  assert.match(ui, /aria-expanded=\{count > 0\}/)
  assert.match(ui, /useBambooPrice\('tutor\.message'\)/)
  assert.match(ui, /onAsk\('این مرحله رو بیشتر توضیح بده', \{ \.\.\.focus, step_id: step\.id \}\)/)
  assert.match(ui, /onCorrect\(text\.trim\(\), message_id\)/)
  assert.match(ui, /status === 'unsupported' \|\| status === 'insufficient'/)
  assert.match(ui, /card\.guidance \|\| 'این بخش رو واضح‌تر بنویس یا عکس تازه بفرست\.'/)
  assert.match(ui, /card\.suggestions\?\.slice\(0, 3\)/)
  assert.match(tutor, /<ImageReadingCard/)
  assert.match(tutor, /<TeachingCards/)
})
