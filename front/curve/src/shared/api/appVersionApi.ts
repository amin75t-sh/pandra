import { apiFetch } from './client'

/** `GET /api/app/version` — whether this build is behind what is deployed. */
export interface AppVersionInfo {
  latest_version: string | null
  update_available: boolean
  /** Some release newer than this build is mandatory: the app must update. */
  force: boolean
  /** "What's new" text staff wrote in the panel; null means use the default copy. */
  notes: string | null
}

// No auth header: the check has to reach the login screens too.
export const getAppVersion = (current: string) =>
  apiFetch<AppVersionInfo>(`/api/app/version?current=${encodeURIComponent(current)}`, {
    timeoutMs: 10_000,
  })
