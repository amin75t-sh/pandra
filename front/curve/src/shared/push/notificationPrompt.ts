/**
 * Android 13+ native notification permission prompt, handed from
 * `TwaLauncherActivity` via `?notif=dialog` or `?notif=settings`.
 *
 * The Android app no longer blocks launch with a pre-open dialog; instead it
 * passes the permission state on the start URL. We capture and strip `?notif=`
 * at startup (before the router snapshots the URL) so it survives login and
 * profile completion, then `NotificationPermissionSheet` shows once Home has
 * loaded. Tapping its CTA opens `pandra://notifications`, where the native
 * `NotificationPermissionActivity` triggers Android's system permission dialog
 * or app notification settings.
 */
import {
  clearNotificationPrompt,
  getNotificationPrompt,
  saveNotificationPrompt,
} from '../../utils/storage'
import type { NotificationPromptMode } from '../../utils/storage'

const PARAM = 'notif'
const TWA_PARAM = 'src'
const TWA_VALUE = 'twa'

/** Custom scheme handled by the Android app's NotificationPermissionActivity. */
export const NOTIFICATION_PERMISSION_URL = 'pandra://notifications'

/**
 * Capture `?notif=` and remove it from the address bar before router creation.
 * If this is a fresh TWA launch (`?src=twa`) without `notif`, notifications are
 * already granted (or pre-Android 13), so any stale prompt from an earlier
 * session is cleared.
 */
export function resolveNotificationPrompt(): void {
  const url = new URL(window.location.href)
  const raw = url.searchParams.get(PARAM)
  if (raw === 'dialog' || raw === 'settings') {
    saveNotificationPrompt(raw)
  } else if (raw !== null || url.searchParams.get(TWA_PARAM) === TWA_VALUE) {
    clearNotificationPrompt()
  }
  if (raw !== null) {
    url.searchParams.delete(PARAM)
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
  }
}

export function getPendingNotificationPrompt(): NotificationPromptMode | null {
  return getNotificationPrompt()
}

export function dismissNotificationPrompt(): void {
  clearNotificationPrompt()
}
