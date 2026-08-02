import { useEffect, useState } from 'react'
import { BASE } from '../api/client'

export type ConnectionStatus = 'online' | 'offline' | 'unreachable'

/** How often to re-check the backend while the browser reports being online. */
const POLL_MS = 30_000
const PROBE_TIMEOUT_MS = 5_000

/**
 * Real connection status, not a hardcoded green dot.
 *
 * `navigator.onLine` only tells us whether the device has *a* network, so a
 * reachable-backend probe against /health distinguishes the two failure modes
 * the student actually cares about:
 *   - `offline`     — the device has no network at all
 *   - `unreachable` — the device is online but our backend isn't answering
 */
export function useOnlineStatus(): ConnectionStatus {
  const [status, setStatus] = useState<ConnectionStatus>(() =>
    navigator.onLine ? 'online' : 'offline',
  )

  useEffect(() => {
    let cancelled = false
    let timer: number | undefined

    async function probe() {
      if (!navigator.onLine) {
        if (!cancelled) setStatus('offline')
        return
      }
      const controller = new AbortController()
      const abortTimer = window.setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS)
      try {
        const res = await fetch(`${BASE}/health`, { signal: controller.signal })
        if (!cancelled) setStatus(res.ok ? 'online' : 'unreachable')
      } catch {
        if (!cancelled) setStatus('unreachable')
      } finally {
        window.clearTimeout(abortTimer)
      }
    }

    // Probe immediately, then on a slow poll and on every connectivity change.
    void probe()
    timer = window.setInterval(probe, POLL_MS)
    const onOnline = () => void probe()
    const onOffline = () => setStatus('offline')
    window.addEventListener('online', onOnline)
    window.addEventListener('offline', onOffline)

    return () => {
      cancelled = true
      window.clearInterval(timer)
      window.removeEventListener('online', onOnline)
      window.removeEventListener('offline', onOffline)
    }
  }, [])

  return status
}
