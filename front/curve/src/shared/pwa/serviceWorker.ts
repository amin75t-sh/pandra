import { registerSW } from 'virtual:pwa-register'

/** This bundle's build id (see vite.config.ts); "dev" under the dev server. */
export const APP_VERSION = __APP_VERSION__

let registration: ServiceWorkerRegistration | undefined
let workerWaiting = false
const waitingListeners = new Set<() => void>()
let reloading = false

function reloadOnce() {
  if (reloading) return
  reloading = true
  window.location.reload()
}

/**
 * Registers the service worker. Called once from main.tsx.
 *
 * The worker is built in "prompt" mode: a new build installs in the background
 * and waits, and the open page keeps running against the precache it started
 * with. Nothing activates it except `applyUpdate()` — the update sheet's
 * button — or the learner closing every window of the app.
 */
export function initServiceWorker() {
  if (!('serviceWorker' in navigator)) return

  // A controller replacing an existing one means a new build just activated —
  // from this tab's button or from another tab's. Either way this page is old
  // JS on a new precache, so it reloads. The very first install (no previous
  // controller) is not an update and must not reload anything.
  const hadController = Boolean(navigator.serviceWorker.controller)
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (hadController) reloadOnce()
  })

  registerSW({
    immediate: true,
    onRegisteredSW(_url, r) {
      registration = r
    },
    onNeedRefresh() {
      workerWaiting = true
      waitingListeners.forEach((fn) => fn())
    },
    // Workbox would reload on its own; route it through the same guard.
    onNeedReload: reloadOnce,
  })
}

/** Whether a newer build has already installed and is waiting to activate. */
export const isWorkerWaiting = () => workerWaiting

/** Subscribe to "a newer build finished installing". Returns an unsubscribe. */
export function onWorkerWaiting(fn: () => void): () => void {
  waitingListeners.add(fn)
  return () => {
    waitingListeners.delete(fn)
  }
}

/** Asks the browser to look for a new sw.js now instead of on its own schedule. */
export function checkForWorkerUpdate() {
  registration?.update().catch(() => {})
}

/** Resolves with the waiting worker once the installing one finishes, or null. */
function waitForWaiting(reg: ServiceWorkerRegistration, timeoutMs: number): Promise<ServiceWorker | null> {
  if (reg.waiting) return Promise.resolve(reg.waiting)
  return new Promise((resolve) => {
    const timer = window.setTimeout(() => finish(reg.waiting ?? null), timeoutMs)
    function finish(worker: ServiceWorker | null) {
      window.clearTimeout(timer)
      reg.removeEventListener('updatefound', watchInstalling)
      resolve(worker)
    }
    function watchInstalling() {
      const worker = reg.installing
      if (!worker) return
      worker.addEventListener('statechange', () => {
        if (worker.state === 'installed') finish(reg.waiting ?? worker)
        else if (worker.state === 'redundant') finish(null)
      })
    }
    reg.addEventListener('updatefound', watchInstalling)
    watchInstalling()
  })
}

/**
 * Moves this device onto the deployed build. The backend can know about a
 * release before the browser has fetched the new sw.js, so this fetches it
 * first and waits (bounded) for it to install, then tells it to take over;
 * `controllerchange` above does the reload.
 *
 * Every path ends in a reload. Without a worker (unsupported browser, private
 * mode) that alone is enough: index.html is served no-store.
 */
export async function applyUpdate(): Promise<void> {
  const reg = registration ?? (await navigator.serviceWorker?.getRegistration().catch(() => undefined))
  if (!reg) {
    reloadOnce()
    return
  }
  await reg.update().catch(() => {})
  const waiting = await waitForWaiting(reg, 10_000)
  if (!waiting) {
    reloadOnce()
    return
  }
  // Posted straight to the worker rather than through Workbox's helper, which
  // only sends it after its own `waiting` event — one that never fires when the
  // worker was found here rather than at page load.
  waiting.postMessage({ type: 'SKIP_WAITING' })
  // If activation stalls, reload anyway rather than leave a spinner forever.
  window.setTimeout(reloadOnce, 5_000)
}
