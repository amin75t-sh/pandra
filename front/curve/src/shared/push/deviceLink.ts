/**
 * Binding this phone's push notifications to whoever is logged in.
 *
 * Pushes come from the Android app, never from the web: the app owns the
 * Firebase token. But the app has no session — the student logs in here, in
 * the browser — so neither side can tie the two together alone. The app
 * solves its half by putting a signed claim on the start URL it opens us at
 * (`?device_claim=…`, see the app's push/DeviceClaim.kt); this module solves
 * the other half by presenting that claim to the backend with the student's
 * bearer token. From then on, a push the panel sends to their phone number
 * reaches this phone.
 *
 * In a plain browser tab no claim ever arrives, and every function here is a
 * no-op.
 */
import { apiFetch, ApiError } from '../api/client'
import {
  clearDeviceClaim, clearDeviceId, getDeviceClaim, getDeviceId, getToken,
  saveDeviceClaim, saveDeviceId,
} from '../../utils/storage'

const PARAM = 'device_claim'

/** A first launch can race the app's own registration; see claimThisDevice. */
const NOT_REGISTERED_RETRIES = 3
const RETRY_DELAY_MS = 5_000

/**
 * Keep the claim and take it off the address bar. Called once at startup,
 * before the router reads the URL, so the claim never lands in history, in a
 * shared link, or in a bookmark.
 */
export function resolveDeviceClaim(): void {
  const url = new URL(window.location.href)
  const claim = url.searchParams.get(PARAM)
  if (claim === null) return
  if (claim) saveDeviceClaim(claim)
  url.searchParams.delete(PARAM)
  window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
}

let inFlight: Promise<void> | null = null

/**
 * Present the waiting claim, if there is one and someone is logged in.
 *
 * Kept until it succeeds or is refused outright. A 404 means the app has not
 * finished registering this install yet — the web app came up faster than the
 * app's own request — so it is retried shortly, not dropped. A 400/403 means
 * the claim is malformed or expired; the app mints a fresh one on its next
 * launch, so this one is let go.
 */
export function claimThisDevice(): Promise<void> {
  inFlight ??= attempt(0).finally(() => {
    inFlight = null
  })
  return inFlight
}

async function attempt(tries: number): Promise<void> {
  const claim = getDeviceClaim()
  const token = getToken()
  if (!claim || !token) return
  try {
    const res = await apiFetch<{ install_id: string }>('/api/app/devices/claim', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: JSON.stringify({ claim }),
    })
    saveDeviceId(res.install_id)
    clearDeviceClaim()
  } catch (e) {
    if (!(e instanceof ApiError)) return
    if (e.status === 404 && tries < NOT_REGISTERED_RETRIES) {
      await new Promise((resolve) => window.setTimeout(resolve, RETRY_DELAY_MS))
      return attempt(tries + 1)
    }
    if (e.status === 400 || e.status === 403) clearDeviceClaim()
    // Anything else (offline, 5xx): keep the claim for the next boot.
  }
}

/**
 * Logout: stop sending this student's pushes to this phone. `token` is passed
 * in because the session is being torn down around this call. Best-effort —
 * if it does not reach the backend, the next student to log in here claims
 * the phone anyway.
 */
export function unlinkThisDevice(token: string | null): void {
  const installId = getDeviceId()
  clearDeviceId()
  if (!installId || !token) return
  void apiFetch<void>('/api/app/devices/unlink', {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
    body: JSON.stringify({ install_id: installId }),
  }).catch(() => undefined)
}
