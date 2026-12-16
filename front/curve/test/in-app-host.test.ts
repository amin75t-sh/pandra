import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

function memoryStorage() {
  const values = new Map<string, string>()
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => {
      values.set(key, String(value))
    },
    removeItem: (key: string) => {
      values.delete(key)
    },
    clear: () => values.clear(),
  }
}

const localStorage = memoryStorage()
const sessionStorage = memoryStorage()
let appDisplayMode = true

Object.assign(globalThis, {
  localStorage,
  sessionStorage,
  document: { referrer: '' },
  window: { matchMedia: () => ({ matches: appDisplayMode }) },
})

const host = await import('../src/shared/hooks/useInAppHost.ts')

function reset({ inApp = false, store = null, displayMode = true } = {}) {
  localStorage.clear()
  sessionStorage.clear()
  appDisplayMode = displayMode
  if (inApp) localStorage.setItem('ta.inAppHost', '1')
  if (store) localStorage.setItem('store_channel', store)
}

test('a plain browser tab has no native blocker', () => {
  reset()
  assert.equal(host.inAppHost(), false)
  assert.equal(host.supportsNativeBlocker(), false)
  assert.equal(host.useSupportsNativeBlocker(), false)
})

test('the bazaar app keeps the native blocker', () => {
  reset()
  host.resolveInAppHost('?src=twa&store=bazaar')
  assert.equal(host.inAppHost(), true)
  assert.equal(host.supportsNativeBlocker(), true)
  assert.equal(host.useSupportsNativeBlocker(), true)
})

test('the myket app has no native blocker', () => {
  reset()
  host.resolveInAppHost('?src=twa&store=myket')
  assert.equal(host.inAppHost(), true)
  assert.equal(host.supportsNativeBlocker(), false)
  assert.equal(host.useSupportsNativeBlocker(), false)
})

test('an older app build without a store marker keeps the native blocker', () => {
  reset({ inApp: true })
  assert.equal(host.inAppHost(), true)
  assert.equal(host.supportsNativeBlocker(), true)
})

test('a browser tab with a remembered bazaar marker still has no native blocker', () => {
  reset({ inApp: true, store: 'bazaar', displayMode: false })
  assert.equal(host.inAppHost(), false)
  assert.equal(host.supportsNativeBlocker(), false)
})

test('the focus tab only links to the native blocker where the build supports it', () => {
  const nav = readFileSync(
    new URL('../src/shared/components/BottomNav.tsx', import.meta.url),
    'utf8',
  )
  assert.match(nav, /useSupportsNativeBlocker/)
  assert.match(nav, /const hasNativeBlocker = useSupportsNativeBlocker\(\)/)
  assert.match(nav, /const nativeLink = hasNativeBlocker && tab\.key === 'focus'/)
  assert.doesNotMatch(nav, /inApp && tab\.key === 'focus'/)
  assert.match(nav, /href: APP_BLOCKER_URL/)
  assert.match(nav, /href: '\/app\/focus'/)
})
