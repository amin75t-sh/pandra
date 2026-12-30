import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
const entryCtx = read('../src/shared/entry/entryContext.ts')
const entryProvider = read('../src/shared/entry/EntryProvider.tsx')
const authProvider = read('../src/shared/context/AuthProvider.tsx')
const home = read('../src/pages/Home/HomePage.tsx')
const providers = read('../src/app/providers.tsx')

test('entry store supports send, signin, record, navigate and single-consume take', () => {
  assert.match(entryCtx, /kind: 'send'; id: string/)
  assert.match(entryCtx, /kind: 'signin' \| 'record'/)
  assert.match(entryCtx, /kind: 'navigate'; path: string/)
  assert.match(entryCtx, /const ready = Boolean\(!hydrating && owner && token && user\?\.is_complete\)/)
  assert.match(entryCtx, /function take\(\)[\s\S]*if \(!ready \|\| changed\) return[\s\S]*pending\.current[\s\S]*request\(\)/)
  assert.match(entryProvider, /<EntryContext\.Provider value=\{useEntryState\(\)\}>/)
  assert.match(providers, /EntryProvider/)
})

test('logout and account switch clear drafts, handoff, conversations, and pending intent', () => {
  assert.match(authProvider, /window\.dispatchEvent\(new Event\('entry:logout'\)\)/)
  assert.match(entryCtx, /window\.addEventListener\('entry:logout', clear\)/)
  assert.match(entryCtx, /conversations\.current\.clear\(\)/)
  assert.match(entryCtx, /setHandoff\(undefined\)/)
  assert.match(entryCtx, /setDraft\(\{ text: '' \}\)/)
  assert.match(entryCtx, /const changed = Boolean\(owner && draft\.owner && draft\.owner !== owner\)/)
  assert.match(entryCtx, /if \(changed\) \{[\s\S]*conversations\.current\.clear\(\)[\s\S]*request\(\)/)
})

test('guest photo draft stays in memory with objectURL cleanup and no upload while guest', () => {
  assert.doesNotMatch(entryCtx, /localStorage|sessionStorage/)
  const preview = read('../src/pages/Tutor/usePreview.ts')
  assert.match(home, /usePreview\(draft\.file\)/)
  assert.match(preview, /URL\.createObjectURL\(file\)/)
  assert.match(preview, /URL\.revokeObjectURL\(url\)/)
  assert.doesNotMatch(home, /uploadTutorImage/)
  assert.match(home, /if \(ready\) return perform\(action\)/)
})
