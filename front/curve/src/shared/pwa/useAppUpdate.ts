import { useCallback, useEffect, useRef, useState } from 'react'
import { getAppVersion } from '../api/appVersionApi'
import { APP_VERSION, checkForWorkerUpdate, isWorkerWaiting, onWorkerWaiting } from './serviceWorker'

export interface PendingUpdate {
  /** The deployed build, or null when only the service worker has seen it. */
  version: string | null
  force: boolean
  notes: string | null
}

/** How often an app left open re-checks, and the floor between two checks. */
const POLL_MS = 15 * 60_000
const MIN_GAP_MS = 60_000

// "Later" lasts until the app is opened again — module state, not storage, so a
// reload or a fresh launch forgets it and asks again.
let dismissedVersion: string | null | undefined

/**
 * Whether this build is behind, and whether it must update.
 *
 * Two sources, so a deploy reaches the learner even if one is missing:
 * the backend (`/api/app/version`, which also carries "force" and the notes
 * staff wrote) and the service worker noticing a new sw.js on its own. The
 * check runs at startup, whenever the app comes back to the foreground, and
 * every 15 minutes while it stays open — so a release staff mark as forced
 * reaches a learner who already tapped "later", without a reload.
 *
 * Failures are silent: an offline learner is not told anything about updates.
 */
export function useAppUpdate() {
  const [pending, setPending] = useState<PendingUpdate | null>(null)
  const [, setDismissTick] = useState(0)
  const lastCheck = useRef(0)

  const check = useCallback(async (force = false) => {
    if (APP_VERSION === 'dev') return
    const now = Date.now()
    if (!force && now - lastCheck.current < MIN_GAP_MS) return
    lastCheck.current = now
    checkForWorkerUpdate()
    try {
      const info = await getAppVersion(APP_VERSION)
      if (info.update_available) {
        setPending({ version: info.latest_version, force: info.force, notes: info.notes })
      } else if (isWorkerWaiting()) {
        // The new build is installed but the backend has not recorded it (yet,
        // or registration is not configured): still offer it, never force it.
        setPending((prev) => prev ?? { version: null, force: false, notes: null })
      } else {
        setPending(null)
      }
    } catch {
      if (isWorkerWaiting()) setPending((prev) => prev ?? { version: null, force: false, notes: null })
    }
  }, [])

  useEffect(() => {
    void check(true)
    const unsubscribe = onWorkerWaiting(() => void check(true))
    const onVisible = () => {
      if (document.visibilityState === 'visible') void check()
    }
    document.addEventListener('visibilitychange', onVisible)
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void check()
    }, POLL_MS)
    return () => {
      unsubscribe()
      document.removeEventListener('visibilitychange', onVisible)
      window.clearInterval(timer)
    }
  }, [check])

  const dismiss = useCallback(() => {
    if (!pending || pending.force) return
    dismissedVersion = pending.version
    setDismissTick((n) => n + 1)
  }, [pending])

  // A forced update ignores "later": staff can flip a release to forced after
  // the learner dismissed it as optional.
  const visible = Boolean(pending && (pending.force || dismissedVersion !== pending.version))

  return { pending, visible, dismiss }
}
