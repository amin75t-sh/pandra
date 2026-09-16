/**
 * Whether the web app is running inside the native Android app (a Trusted Web
 * Activity) rather than a plain browser tab.
 *
 * The app appends `?src=twa` to the URL it opens. Same shape as
 * `useBottomNavHidden`: the flag is mirrored into sessionStorage on the way
 * past, because the first in-app navigation drops the query string.
 */
import { getInAppHost, saveInAppHost } from '../../utils/storage'

/** Query parameter the native app adds to its start URL. */
const PARAM = 'src'
const VALUE = 'twa'

/** Custom scheme the app's Flutter App Blocker activity answers on. */
export const APP_BLOCKER_URL = 'pandra://blocker'

export function resolveInAppHost(search: string): boolean {
  const value = new URLSearchParams(search).get(PARAM)
  if (value === null) return getInAppHost()
  const inApp = value === VALUE
  saveInAppHost(inApp)
  return inApp
}

/**
 * Called during render; resolving only mirrors the URL into storage, so
 * re-renders and StrictMode's double render store the same value.
 */
export function useInAppHost(): boolean {
  return resolveInAppHost(window.location.search)
}
