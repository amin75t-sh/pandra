import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { submitTurn, readTurn, switchSubject } from '../src/shared/api/turnApi.ts'

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
const controller = read('../src/pages/Tutor/turnController.ts')

test('turnApi calls exact endpoints with Bearer token and expected payloads', async () => {
  const prevFetch = globalThis.fetch
  const prevStorage = (globalThis as { localStorage?: unknown }).localStorage
  const prevWindow = (globalThis as { window?: unknown }).window
  const calls: Array<{ url: string; method: string; auth: string | null; body?: string }> = []

  const store = new Map<string, string>([['auth.token', 'tok-123']])
  ;(globalThis as { localStorage: Storage }).localStorage = {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => { store.set(k, v) },
    removeItem: (k: string) => { store.delete(k) },
    clear: () => { store.clear() },
    key: (i: number) => [...store.keys()][i] ?? null,
    get length() { return store.size },
  }
  ;(globalThis as { window: unknown }).window = {
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
    dispatchEvent: () => true,
  }

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const h = new Headers(init?.headers)
    calls.push({
      url: String(input),
      method: init?.method ?? 'GET',
      auth: h.get('Authorization'),
      body: typeof init?.body === 'string' ? init.body : undefined,
    })
    return new Response(JSON.stringify({ status: 'processing', request_id: 'r-1' }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  }) as typeof fetch

  try {
    const ac = new AbortController()
    await submitTurn(
      { request_id: 'r-1', text: 'سؤال', session_id: 's-1', expected_revision: 0 },
      ac.signal,
    )
    await readTurn('r-1', ac.signal)
    await switchSubject('s-1', 'فیزیک', 0, ac.signal)

    assert.equal(calls.length, 3)
    assert.ok(calls[0].url.endsWith('/api/app/tutor/turns'))
    assert.equal(calls[0].method, 'POST')
    assert.deepEqual(JSON.parse(calls[0].body!), {
      request_id: 'r-1',
      text: 'سؤال',
      session_id: 's-1',
      expected_revision: 0,
    })
    assert.ok(calls[1].url.endsWith('/api/app/tutor/turns/r-1'))
    assert.equal(calls[1].method, 'GET')
    assert.ok(calls[2].url.endsWith('/api/app/tutor/sessions/s-1/subject'))
    assert.equal(calls[2].method, 'PATCH')
    assert.deepEqual(JSON.parse(calls[2].body!), { subject: 'فیزیک', expected_revision: 0 })
    assert.ok(calls.every((c) => c.auth?.startsWith('Bearer ')))
  } finally {
    globalThis.fetch = prevFetch
    if (prevStorage === undefined) delete (globalThis as { localStorage?: unknown }).localStorage
    else (globalThis as { localStorage: unknown }).localStorage = prevStorage
    if (prevWindow === undefined) delete (globalThis as { window?: unknown }).window
    else (globalThis as { window: unknown }).window = prevWindow
  }
})

test('turnController deduplicates uploads, checks status on network loss, and handles 404/405 without legacy retry', () => {
  assert.match(controller, /const uploads = useRef\(new WeakMap<File, string>\(\)\)/)
  assert.match(controller, /if \(!uploads\.current\.has\(file\)\)/)
  assert.match(controller, /const updated = await switchSubject\(session\.id, action\.subject, session\.revision, signal\)/)
  assert.match(controller, /request\.current\.expected_revision = updated\.subject_revision/)
  assert.match(controller, /if \(receipt && \(status === 0 \|\| status === 408 \|\| status >= 500\)\)[\s\S]*return await run\(\{ receipt \}\)/)
  assert.match(controller, /status === 404 \|\| status === 405[\s\S]*نسخهٔ سرور رو بررسی کن/)
  assert.match(controller, /if \(status !== 402 && status !== 401\)/)
  assert.doesNotMatch(controller, /\/sessions\/.*\/messages/)
})
