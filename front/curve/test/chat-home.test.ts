import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { destination, latestChat } from '../src/pages/Home/homeActions.ts'

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
const home = read('../src/pages/Home/HomePage.tsx')
const nav = read('../src/shared/components/BottomNav.tsx')
const guard = read('../src/shared/components/AuthGuard.tsx')
const router = read('../src/app/router.tsx')
const exams = read('../src/pages/Home/ExamsPage.tsx')

test('latestChat picks newest nonempty chat and ignores empty ones', () => {
  const empty = { id: 'e', message_count: 0 }
  const newest = { id: 'n', message_count: 3 }
  const older = { id: 'o', message_count: 5 }
  assert.equal(latestChat([empty, newest, older])?.id, newest.id)
  assert.equal(latestChat([empty]), null)
  assert.equal(latestChat([]), null)
})

test('destination allows only safe internal return routes', () => {
  assert.equal(destination('/app/tutor?session=abc'), '/app/tutor?session=abc')
  assert.equal(destination('/app/exams'), '/app/exams')
  assert.equal(destination('/notifications'), '/notifications')
  for (const bad of [
    'https://evil.example/app/tutor',
    '//evil.example/app/tutor',
    '/app/home',
    '/app/roadmap/../phone',
    '/app/%2e%2e/phone',
    '/app/tutor#hash',
    null,
    undefined,
  ]) {
    assert.equal(destination(bad), null)
  }
})

test('home keeps guest view private, preserves 5 tabs, and guards protected routes', () => {
  const labels = [...nav.matchAll(/label: '([^']+)'/g)].map((m) => m[1])
  assert.deepEqual(labels, ['درسنامه', 'آزمون', 'پاندرابات', 'تمرکز', 'پروفایل'])

  // Member-only components never mount for guests.
  assert.match(home, /\{member && \([\s\S]*<Resume key=\{member\.id\}/)
  assert.match(home, /\{member && \([\s\S]*<FreeCreditNotice \/>/)
  assert.match(home, /\{member \? \([\s\S]*<BambooChip tone="light" \/>/)
  assert.match(home, /\{member && \([\s\S]*<TutorHistorySheet/)

  // Public home, protected tutor & exams, native focus routed through gate().
  const publicRoutes = router.split('element: <AuthGuard />')[0]
  assert.match(publicRoutes, /path: '\/app\/home',[\s\S]*import\('\.\.\/pages\/Home\/HomePage'\)\)\.HomePage/)
  assert.match(router, /element: <AuthGuard \/>[\s\S]*\/app\/exams[\s\S]*\/app\/tutor/)
  assert.match(guard, /if \(!token \|\| !user\?\.id \|\| !user\.is_complete\)[\s\S]*to="\/app\/home"/)
  assert.match(home, /if \(path === '\/app\/focus' && nativeFocus\) window\.location\.assign\(APP_BLOCKER_URL\)/)
  assert.match(exams, /!isPrimaryUser\(user\)/)
})
