import test from 'node:test'
import assert from 'node:assert/strict'

import {
  EMPTY_CAPABILITIES,
  clearPrimaryCaches,
  gradeOptions,
  isPrimaryGrade,
  isPrimaryUser,
  primaryGradeCode,
  profilePayload,
  saveProfileWithCachePolicy,
  visibleSubjects,
} from '../src/shared/primary'

const SENIOR = { grade: 'دوازدهم', field: 'ریاضی و فیزیک' }
const PRIMARY = { grade: 'چهارم', field: null }
const OFF = { primary_grades: [], primary_active: false, primary_learning: false }
const ON = { primary_grades: ['3', '4', '5', '6'], primary_active: true, primary_learning: false }

test('primary profile payload always clears field', () => {
  const primary = { display_name: ' سارا ', grade: 'چهارم', field: 'علوم تجربی' }
  const payload = profilePayload(primary)
  assert.equal(payload.field, null)
  assert.equal(payload.grade, 'چهارم')
  assert.equal(payload.display_name, 'سارا')
  const senior = profilePayload({ display_name: 'علی', grade: 'دهم', field: ' ریاضی و فیزیک ' })
  assert.equal(senior.field, 'ریاضی و فیزیک')
})

test('gradeOptions keeps V1 options when primary is off; keeps existing primary grade', () => {
  assert.equal(gradeOptions(OFF, SENIOR).length, 3)
  assert.deepEqual(gradeOptions(OFF, SENIOR).map((o) => o.value), ['دهم', 'یازدهم', 'دوازدهم'])
  assert.deepEqual(gradeOptions(ON, SENIOR).slice(0, 4).map((o) => o.value),
    ['سوم', 'چهارم', 'پنجم', 'ششم'])
  // existing primary learner keeps their option visible while V2 is off
  const disabledExisting = gradeOptions(OFF, PRIMARY)
  assert.equal(disabledExisting[0].value, 'چهارم')
  assert.equal(disabledExisting.length, 4)
  // a grade not enabled by capabilities is not offered to a new learner
  const partial = gradeOptions({ ...EMPTY_CAPABILITIES, primary_grades: ['4'] }, SENIOR)
  assert.deepEqual(partial.map((o) => o.value), ['چهارم', 'دهم', 'یازدهم', 'دوازدهم'])
})

test('primary grade normalization handles labels and rejects high-school/fractions', () => {
  assert.equal(primaryGradeCode('سوم'), '3')
  assert.equal(primaryGradeCode('پایه چهارم'), '4')
  assert.equal(primaryGradeCode('کلاس پنجم'), '5')
  assert.equal(primaryGradeCode('۶'), '6')
  assert.equal(primaryGradeCode('ششم دبستان'), '6')
  assert.equal(primaryGradeCode('دهم'), null)
  assert.equal(primaryGradeCode('یازدهم'), null)
  assert.equal(primaryGradeCode('هفتم'), null)
  assert.equal(primaryGradeCode(''), null)
  assert.equal(isPrimaryGrade('سوم'), true)
  assert.equal(isPrimaryGrade('دوازدهم'), false)
  assert.equal(isPrimaryUser(PRIMARY), true)
  assert.equal(isPrimaryUser(SENIOR), false)
  assert.equal(isPrimaryUser(null), false)
})

test('visibleSubjects never falls back to high-school subjects for primary', () => {
  assert.deepEqual(visibleSubjects([], PRIMARY), [])
  const subjects = [
    { subject: 'شیمی', subject_en: 'chemistry', available: true, for_learner: true },
    { subject: 'ریاضی', subject_en: 'math', available: true, for_learner: true },
    { subject: 'علوم تجربی', subject_en: 'science', available: true, for_learner: true },
    { subject: 'فارسی', subject_en: 'farsi', available: false, for_learner: true },
    { subject: 'نگارش', subject_en: 'writing', available: true, for_learner: false },
  ]
  const visible = visibleSubjects(subjects, PRIMARY)
  assert.deepEqual(visible.map((s) => s.subject_en), ['math', 'science'])
  // V1 learners keep every subject the backend offered
  assert.equal(visibleSubjects(subjects, SENIOR).length, subjects.length)
  // subject list failure for a primary learner yields an empty picker (no fallback)
  assert.deepEqual(visibleSubjects(subjects, PRIMARY).filter((s) => s.subject_en === 'chemistry'), [])
})

test('clearPrimaryCaches removes subject cache, last chat id and temp image urls', () => {
  const makeStore = (initial) => {
    const map = new Map(Object.entries(initial))
    return {
      get length() { return map.size },
      key(i) { return [...map.keys()][i] ?? null },
      removeItem(k) { map.delete(k) },
      remaining() { return Object.fromEntries(map) },
    }
  }
  const local = makeStore({
    'ta.tutor.lastSession': 's1',
    'ta.primary.subjects': '["math"]',
    'tutor.draft.s1': 'draft',
    'ta.primaryImageUrls': '{"a":"blob:x"}',
    'tutor.image.url.s1': 'blob:y',
    'auth.token': 'keep-me',
  })
  const session = makeStore({ 'ta.primary.subjectCache': 'x', 'keep': '1' })
  clearPrimaryCaches({ localStorage: local, sessionStorage: session })
  assert.deepEqual(local.remaining(), { 'auth.token': 'keep-me' })
  assert.deepEqual(session.remaining(), { 'keep': '1' })
})

test('profile save clears private caches only after confirmed account/grade change', async () => {
  const makeStore = (initial) => {
    const map = new Map(Object.entries(initial))
    return {
      get length() { return map.size },
      key(i) { return [...map.keys()][i] ?? null },
      removeItem(k) { map.delete(k) },
      remaining() { return Object.fromEntries(map) },
    }
  }
  const seed = () => ({
    local: makeStore({
      'tutor.draft.s1': 'draft',
      'ta.tutor.lastSession': 's1',
      'ta.primary.subjects': '["math"]',
      'unrelated.key': 'keep',
    }),
    session: makeStore({
      'tutor.draft.other': 'draft2',
      'session.keep': 'yes',
    }),
  })
  const save = (prev, draft, next) =>
    saveProfileWithCachePolicy(prev, draft, async () => next, {
      localStorage: env.local,
      sessionStorage: env.session,
    })

  // name-only change: no clear
  let env = seed()
  let res = await save({ id: 'u1', grade: 'چهارم' },
    { display_name: 'نام تازه', grade: 'چهارم', field: null },
    { id: 'u1', display_name: 'نام تازه', grade: 'چهارم', field: null })
  assert.equal(res.cleared, false)
  assert.equal(env.local.remaining()['tutor.draft.s1'], 'draft')
  assert.equal(env.local.remaining()['ta.tutor.lastSession'], 's1')
  assert.equal(env.session.remaining()['tutor.draft.other'], 'draft2')

  // failed save: throws and preserves everything
  env = seed()
  await assert.rejects(() => saveProfileWithCachePolicy(
    { id: 'u1', grade: 'چهارم' }, { display_name: 'x', grade: 'چهارم', field: null },
    async () => { throw new Error('network') },
    { localStorage: env.local, sessionStorage: env.session }))
  assert.equal(env.local.remaining()['tutor.draft.s1'], 'draft')
  assert.equal(env.local.remaining()['ta.tutor.lastSession'], 's1')

  // same grade: confirm no clear
  env = seed()
  res = await save({ id: 'u1', grade: 'چهارم' }, { display_name: 'سارا', grade: 'چهارم', field: null },
    { id: 'u1', display_name: 'سارا', grade: 'چهارم', field: null })
  assert.equal(res.cleared, false)
  assert.equal(env.session.remaining()['tutor.draft.other'], 'draft2')

  // grade change: clear both storages, preserve unrelated keys
  env = seed()
  res = await save({ id: 'u1', grade: 'چهارم' }, { display_name: 'سارا', grade: 'پنجم', field: null },
    { id: 'u1', display_name: 'سارا', grade: 'پنجم', field: null })
  assert.equal(res.cleared, true)
  assert.deepEqual(env.local.remaining(), { 'unrelated.key': 'keep' })
  assert.deepEqual(env.session.remaining(), { 'session.keep': 'yes' })

  // account switch: clear
  env = seed()
  res = await save({ id: 'u1', grade: 'چهارم' }, { display_name: 'سارا', grade: 'چهارم', field: null },
    { id: 'u2', display_name: 'سارا', grade: 'چهارم', field: null })
  assert.equal(res.cleared, true)
  assert.equal(env.local.remaining()['tutor.draft.s1'], undefined)
  assert.equal(env.local.remaining()['ta.tutor.lastSession'], undefined)
  assert.equal(env.session.remaining()['tutor.draft.other'], undefined)
  assert.equal(env.local.remaining()['unrelated.key'], 'keep')

  // logout / session clear removes private data from both storages
  env = seed()
  clearPrimaryCaches({ localStorage: env.local, sessionStorage: env.session })
  assert.deepEqual(env.local.remaining(), { 'unrelated.key': 'keep' })
  assert.deepEqual(env.session.remaining(), { 'session.keep': 'yes' })
})
