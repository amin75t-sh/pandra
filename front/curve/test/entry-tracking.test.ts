import test from 'node:test'
import assert from 'node:assert/strict'

function makeStorage() {
  const map = new Map<string, string>()
  return {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => { map.set(k, v) },
    removeItem: (k: string) => { map.delete(k) },
    clear: () => { map.clear() },
    key: (i: number) => [...map.keys()][i] ?? null,
    get length() { return map.size },
  } as Storage
}

test('visit tracking resolves all channels, dedupes StrictMode start, avoids PII, and witnesses visible step once', async () => {
  const orig = {
    window: (globalThis as { window?: unknown }).window,
    document: (globalThis as { document?: unknown }).document,
    localStorage: (globalThis as { localStorage?: unknown }).localStorage,
    sessionStorage: (globalThis as { sessionStorage?: unknown }).sessionStorage,
    fetch: globalThis.fetch,
  }

  const calls: Array<{ url: string; headers: Record<string, string>; body: Record<string, unknown> }> = []
  let visitSeq = 0
  const local = makeStorage()
  const session = makeStorage()
  const doc = { visibilityState: 'visible' as DocumentVisibilityState }
  const win = {
    matchMedia: (q: string) => ({ matches: q.includes('browser') }),
  }

  ;(globalThis as { localStorage: Storage }).localStorage = local
  ;(globalThis as { sessionStorage: Storage }).sessionStorage = session
  ;(globalThis as { document: { visibilityState: DocumentVisibilityState } }).document = doc
  ;(globalThis as { window: typeof win }).window = win

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const headers: Record<string, string> = {}
    new Headers(init?.headers).forEach((v, k) => { headers[k.toLowerCase()] = v })
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) as Record<string, unknown> : {}
    calls.push({ url: String(input), headers, body })
    if (String(input).endsWith('/analytics/visits')) {
      visitSeq += 1
      return new Response(JSON.stringify({ visit_id: `v-${visitSeq}`, token: `vt-${visitSeq}` }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }
    return new Response(null, { status: 204 })
  }) as typeof fetch

  try {
    const channels: string[] = []

    const probe = async (i: number, appHost: boolean, store: string | null, browserMode: boolean) => {
      if (store) local.setItem('store_channel', store)
      else local.removeItem('store_channel')
      session.removeItem('pandra.open')
      win.matchMedia = () => ({ matches: browserMode })
      const freshMod = await import(`../src/shared/entry/visit.ts?case=${i}`)
      freshMod.startVisit(appHost, '2.0.0')
      await new Promise((r) => setTimeout(r, 10))
      const last = [...calls].reverse().find((c) => c.url.endsWith('/analytics/visits'))
      if (last) channels.push(String(last.body.channel))
    }

    await probe(1, true, 'myket', false)
    await probe(2, true, 'bazaar', false)
    await probe(3, false, null, true)
    await probe(4, true, null, false)
    assert.deepEqual(channels, ['myket', 'bazaar', 'web', 'unknown'])

    const mod = await import('../src/shared/entry/visit.ts?main=1')
    mod.startVisit(false, '2.0.0')
    await new Promise((r) => setTimeout(r, 10))

    // StrictMode duplicate startVisit does not open a second visit.
    const countBefore = calls.filter((c) => c.url.endsWith('/analytics/visits')).length
    mod.startVisit(false, '2.0.0')
    mod.startVisit(false, '2.0.0')
    await new Promise((r) => setTimeout(r, 10))
    assert.equal(calls.filter((c) => c.url.endsWith('/analytics/visits')).length, countBefore)

    // trackEntry sends Visit-Token and closed non-PII payload.
    mod.trackEntry('home_viewed', 'send', 'text')
    await new Promise((r) => setTimeout(r, 10))
    const entryCall = calls.find((c) => c.url.endsWith('/analytics/visits/events'))
    assert.ok(entryCall)
    assert.ok(entryCall.headers['visit-token']?.startsWith('vt-'))
    assert.deepEqual(Object.keys(entryCall.body).sort(), ['entry', 'event_id', 'input_kind', 'type'])
    assert.ok(!('phone' in entryCall.body) && !('text' in entryCall.body))

    // bindVisit sends both Visit-Token and Bearer token.
    mod.bindVisit('bearer-abc')
    await new Promise((r) => setTimeout(r, 10))
    const bindCall = calls.find((c) => c.url.endsWith('/analytics/visits/bind'))
    assert.ok(bindCall)
    assert.equal(bindCall.headers.authorization, 'Bearer bearer-abc')
    assert.ok(bindCall.headers['visit-token']?.startsWith('vt-'))

    // witnessStep ignores hidden tab and dedupes per message_id.
    local.setItem('auth.token', 'bearer-abc')
    doc.visibilityState = 'hidden'
    mod.witnessStep('m-1', 'q-1', 's-1')
    doc.visibilityState = 'visible'
    mod.witnessStep('m-1', 'q-1', 's-1')
    mod.witnessStep('m-1', 'q-1', 's-1')
    await new Promise((r) => setTimeout(r, 10))
    const witnessCalls = calls.filter((c) => c.url.endsWith('/analytics/events') && c.body.event_type === 'first_step_seen')
    assert.equal(witnessCalls.length, 1)
    assert.equal(witnessCalls[0].body.message_id, 'm-1')
  } finally {
    globalThis.fetch = orig.fetch
    if (orig.window === undefined) delete (globalThis as { window?: unknown }).window
    else (globalThis as { window: unknown }).window = orig.window
    if (orig.document === undefined) delete (globalThis as { document?: unknown }).document
    else (globalThis as { document: unknown }).document = orig.document
    if (orig.localStorage === undefined) delete (globalThis as { localStorage?: unknown }).localStorage
    else (globalThis as { localStorage: unknown }).localStorage = orig.localStorage
    if (orig.sessionStorage === undefined) delete (globalThis as { sessionStorage?: unknown }).sessionStorage
    else (globalThis as { sessionStorage: unknown }).sessionStorage = orig.sessionStorage
  }
})
