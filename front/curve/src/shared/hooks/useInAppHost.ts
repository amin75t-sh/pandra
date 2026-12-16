/**
 * Whether the web app is running inside the native Android app (a Trusted Web
 * Activity) rather than a plain browser tab.
 *
 * Two signals, because neither alone is enough:
 *
 * - **A launch marker**, recorded once and kept. The app opens `?src=twa`, and
 *   Chrome sets `document.referrer` to `android-app://<package>` on a TWA
 *   launch. Either one proves the app is installed and did the launching.
 * - **An app display mode**, checked live on every call. True inside the TWA,
 *   false in a browser tab.
 *
 * The marker lives in localStorage so it survives what a TWA session actually
 * does — being resumed from the launcher without re-navigating to the start
 * URL, having its tab restored, or being reloaded in place by a service-worker
 * update. All three re-enter at an arbitrary route with no query string, which
 * is why the earlier sessionStorage-plus-query version silently stopped
 * reporting the app after the first such event.
 *
 * localStorage is shared with ordinary Chrome tabs on this origin, so the
 * marker alone would leak: the display-mode check is what keeps a browser tab
 * from offering a native screen it cannot open.
 */
import { getInAppHost, getStoreChannel, saveInAppHost, saveStoreChannel } from '../../utils/storage'

/** Query parameter the native app adds to its start URL. */
const PARAM = 'src'
const VALUE = 'twa'

/** Referrer scheme Chrome reports for a Trusted Web Activity launch. */
const ANDROID_APP_REFERRER = 'android-app://'

/** Custom scheme the app's Flutter App Blocker activity answers on. */
export const APP_BLOCKER_URL = 'pandra://blocker'

/**
 * Display modes that mean "running as an app" rather than a browser tab. The
 * manifest asks for `standalone` and that is what a TWA reports, but the list
 * is explicit so a Chrome that answers `minimal-ui` or `fullscreen` still
 * counts. Anything unexpected — including a DOM without matchMedia — fails
 * closed to a browser tab, which only ever costs the shortcut.
 */
const APP_DISPLAY_MODES = ['standalone', 'minimal-ui', 'fullscreen']

function isAppDisplayMode(): boolean {
  try {
    return APP_DISPLAY_MODES.some((mode) => window.matchMedia(`(display-mode: ${mode})`).matches)
  } catch {
    return false
  }
}

/**
 * Record a launch signal if this navigation carries one. Called once at
 * startup, before any redirect can drop the query.
 */
export function resolveInAppHost(search: string): boolean {
  const params = new URLSearchParams(search)
  const store = params.get('store')
  if (store === 'bazaar' || store === 'myket') saveStoreChannel(store)
  const value = params.get(PARAM)
  if (value === VALUE || document.referrer.startsWith(ANDROID_APP_REFERRER)) {
    saveInAppHost(true)
  } else if (value !== null) {
    // An explicit `?src=` that isn't ours — an escape hatch for opening the
    // site in a browser after the marker was set on this device.
    saveInAppHost(false)
  }
  return inAppHost()
}

/** Both signals together: launched by the app, and displayed as the app. */
export function inAppHost(): boolean {
  return isAppDisplayMode() && getInAppHost()
}

/** Hook form. Cheap and synchronous; safe to call during render. */
export function useInAppHost(): boolean {
  return inAppHost()
}

/**
 * Whether the native Android build this page runs in has the Flutter App
 * Blocker behind `pandra://blocker`. Bazaar builds (and older builds that
 * predate the `store=` channel marker) do; Myket builds ship without the
 * blocker, so their Focus tab must stay a web route.
 */
export function supportsNativeBlocker(): boolean {
  return inAppHost() && getStoreChannel() !== 'myket'
}

/** Hook form. Cheap and synchronous; safe to call during render. */
export function useSupportsNativeBlocker(): boolean {
  return supportsNativeBlocker()
}
