import { useLocation } from 'react-router-dom'
import { getBottomNavHidden, saveBottomNavHidden } from '../../utils/storage'

/** Query parameter a host (e.g. an embedding app) uses to control the nav. */
const PARAM = 'b'

/**
 * Resolve the bottom-nav flag from a query string and remember it.
 *
 * `?b=none` hides the nav; any other `b` value shows it again. Without the
 * parameter the last choice for this tab is kept, so navigating away from the
 * URL the flag came in on doesn't bring the nav back.
 */
export function resolveBottomNavHidden(search: string): boolean {
  const value = new URLSearchParams(search).get(PARAM)
  if (value === null) return getBottomNavHidden()
  const hidden = value === 'none'
  saveBottomNavHidden(hidden)
  return hidden
}

/**
 * Whether the bottom nav should be hidden app-wide. Called during render:
 * resolving is idempotent (it only mirrors the URL into storage), so re-renders
 * and StrictMode's double render store the same value.
 */
export function useBottomNavHidden(): boolean {
  const { search } = useLocation()
  return resolveBottomNavHidden(search)
}
