const TOKEN_KEY = 'auth.token'
const PENDING_PHONE_KEY = 'auth.pendingPhone'
const BOTTOM_NAV_HIDDEN_KEY = 'ta.bottomNavHidden'
const IN_APP_HOST_KEY = 'ta.inAppHost'
const REFERRAL_CODE_KEY = 'ta.referralCode'
const DEVICE_CLAIM_KEY = 'ta.push.deviceClaim'
const DEVICE_ID_KEY = 'ta.push.deviceId'
const NOTIFICATION_PROMPT_KEY = 'ta.push.notificationPrompt'
const CHAT_DRAFT_PREFIX = 'tutor.draft.'
const LAST_TUTOR_SESSION_KEY = 'ta.tutor.lastSession'
const DIAGNOSTIC_PROGRESS_PREFIX = 'adaptive.diagnostic.'
const GENERATION_KEY_PREFIX = 'adaptive.genKey.'

/**
 * Browser storage helpers.
 *
 * Every read is guarded: Safari private mode and embedded webviews can throw on
 * `localStorage` access, and a storage failure must never take a screen down.
 */
function safeGet(store: Storage, key: string): string | null {
  try {
    return store.getItem(key)
  } catch {
    return null
  }
}

function safeSet(store: Storage, key: string, value: string): void {
  try {
    store.setItem(key, value)
  } catch {
    /* quota or disabled storage — non-fatal */
  }
}

function safeRemove(store: Storage, key: string): void {
  try {
    store.removeItem(key)
  } catch {
    /* non-fatal */
  }
}

/** Bearer-token persistence in localStorage. */
export const saveToken = (t: string): void => safeSet(localStorage, TOKEN_KEY, t)
export const getToken = (): string | null => safeGet(localStorage, TOKEN_KEY)
export const clearToken = (): void => safeRemove(localStorage, TOKEN_KEY)

/**
 * The phone number waiting for OTP verification.
 *
 * Held in sessionStorage rather than React state so a refresh (or the SMS app
 * stealing focus and the tab being reloaded) doesn't bounce the user back to
 * the phone screen mid-verification. Cleared as soon as the session starts.
 */
export const savePendingPhone = (p: string): void =>
  safeSet(sessionStorage, PENDING_PHONE_KEY, p)
export const getPendingPhone = (): string => safeGet(sessionStorage, PENDING_PHONE_KEY) ?? ''
export const clearPendingPhone = (): void => safeRemove(sessionStorage, PENDING_PHONE_KEY)

/**
 * Whether the host opened the app with `?b=none` (bottom nav hidden).
 *
 * Held in sessionStorage because the query string is dropped by the first
 * in-app navigation — the flag has to outlive the URL it arrived on for the
 * rest of this tab's session.
 */
export const saveBottomNavHidden = (hidden: boolean): void =>
  hidden ? safeSet(sessionStorage, BOTTOM_NAV_HIDDEN_KEY, '1') : safeRemove(sessionStorage, BOTTOM_NAV_HIDDEN_KEY)
export const getBottomNavHidden = (): boolean => safeGet(sessionStorage, BOTTOM_NAV_HIDDEN_KEY) === '1'

/**
 * Marker that the native Android app launched this origin at least once.
 *
 * localStorage, not sessionStorage: a TWA gets resumed, tab-restored and
 * reloaded by service-worker updates, and each of those re-enters at an
 * arbitrary route with no query string. A per-session marker is lost the first
 * time that happens. Never read this on its own — `useInAppHost` pairs it with
 * a live display-mode check, because ordinary browser tabs share this storage.
 */
export const saveInAppHost = (inApp: boolean): void =>
  inApp ? safeSet(localStorage, IN_APP_HOST_KEY, '1') : safeRemove(localStorage, IN_APP_HOST_KEY)
export const getInAppHost = (): boolean => safeGet(localStorage, IN_APP_HOST_KEY) === '1'

/**
 * Which store the app was installed from (`?store=bazaar` on its start URL).
 * Kept like the in-app marker, for the same reason: a resumed TWA re-enters
 * with no query string.
 */
const STORE_CHANNEL_KEY = 'store_channel'
export const saveStoreChannel = (store: string): void => safeSet(localStorage, STORE_CHANNEL_KEY, store)
export const getStoreChannel = (): string | null => safeGet(localStorage, STORE_CHANNEL_KEY)

/**
 * The Android app's device claim, waiting for a logged-in session to present
 * it (see shared/push/deviceLink.ts).
 *
 * localStorage for the same reason as the in-app marker above: the claim only
 * arrives on a cold launch's start URL, and the student may take several app
 * resumes to get through OTP before there is a session to bind it to.
 */
export const saveDeviceClaim = (claim: string): void => safeSet(localStorage, DEVICE_CLAIM_KEY, claim)
export const getDeviceClaim = (): string | null => safeGet(localStorage, DEVICE_CLAIM_KEY)
export const clearDeviceClaim = (): void => safeRemove(localStorage, DEVICE_CLAIM_KEY)

/** Which install this session bound, so logout can release that one. */
export const saveDeviceId = (id: string): void => safeSet(localStorage, DEVICE_ID_KEY, id)
export const getDeviceId = (): string | null => safeGet(localStorage, DEVICE_ID_KEY)
export const clearDeviceId = (): void => safeRemove(localStorage, DEVICE_ID_KEY)

/**
 * Pending Android 13+ notification permission prompt for this app launch
 * (`?notif=dialog` or `?notif=settings` from TwaLauncherActivity). Held in
 * sessionStorage so it survives splash/OTP/profile redirects until Home loads,
 * then clears once acted on or dismissed for this launch.
 */
export type NotificationPromptMode = 'dialog' | 'settings'
export const saveNotificationPrompt = (mode: NotificationPromptMode): void =>
  safeSet(sessionStorage, NOTIFICATION_PROMPT_KEY, mode)
export const getNotificationPrompt = (): NotificationPromptMode | null => {
  const value = safeGet(sessionStorage, NOTIFICATION_PROMPT_KEY)
  return value === 'dialog' || value === 'settings' ? value : null
}
export const clearNotificationPrompt = (): void => safeRemove(sessionStorage, NOTIFICATION_PROMPT_KEY)

/**
 * A referral code captured from `?ref=`, waiting for the new account to claim
 * it. Stored as JSON `{code, at}` (see shared/referral/referral.ts) in
 * localStorage: the invitee may close the tab between landing and signing up.
 */
// `localStorage` itself can throw on access (blocked storage), and these run at
// boot from main.tsx — so resolve it inside the guard.
export const saveReferralCode = (raw: string): void => {
  try {
    safeSet(localStorage, REFERRAL_CODE_KEY, raw)
  } catch {
    /* non-fatal */
  }
}
export const getReferralCode = (): string | null => {
  try {
    return safeGet(localStorage, REFERRAL_CODE_KEY)
  } catch {
    return null
  }
}
export const clearReferralCodeStorage = (): void => {
  try {
    safeRemove(localStorage, REFERRAL_CODE_KEY)
  } catch {
    /* non-fatal */
  }
}

/**
 * Unsent chat text, kept per tutor session so switching subjects (or leaving
 * the page entirely) doesn't discard what the student was typing.
 */
export const saveChatDraft = (sessionId: string, text: string): void => {
  if (text.trim()) safeSet(localStorage, CHAT_DRAFT_PREFIX + sessionId, text)
  else safeRemove(localStorage, CHAT_DRAFT_PREFIX + sessionId)
}
export const getChatDraft = (sessionId: string): string =>
  safeGet(localStorage, CHAT_DRAFT_PREFIX + sessionId) ?? ''
export const clearChatDraft = (sessionId: string): void =>
  safeRemove(localStorage, CHAT_DRAFT_PREFIX + sessionId)

/** Which conversation to reopen when the student returns to the Tutor page.
 * A stale id is harmless — the page falls back to the newest chat on 404. */
export const saveLastTutorSession = (sessionId: string): void =>
  safeSet(localStorage, LAST_TUTOR_SESSION_KEY, sessionId)

export const getLastTutorSession = (): string | null =>
  safeGet(localStorage, LAST_TUTOR_SESSION_KEY)

export const clearLastTutorSession = (): void =>
  safeRemove(localStorage, LAST_TUTOR_SESSION_KEY)

/**
 * In-progress diagnostic answers, kept per session.
 *
 * `POST .../diagnostic/start` is not idempotent — it regenerates a fresh quiz
 * from the LLM every time — so a reload must restore the already-fetched
 * questions/answers from here rather than starting over and burning another
 * generation call.
 */
export interface DiagnosticProgress {
  diagnosticId: string
  questions: unknown[]
  answers: Record<string, unknown>
}

export const saveDiagnosticProgress = (sessionId: string, progress: DiagnosticProgress): void =>
  safeSet(sessionStorage, DIAGNOSTIC_PROGRESS_PREFIX + sessionId, JSON.stringify(progress))

export const getDiagnosticProgress = (sessionId: string): DiagnosticProgress | null => {
  const raw = safeGet(sessionStorage, DIAGNOSTIC_PROGRESS_PREFIX + sessionId)
  if (!raw) return null
  try {
    return JSON.parse(raw) as DiagnosticProgress
  } catch {
    return null
  }
}

export const clearDiagnosticProgress = (sessionId: string): void =>
  safeRemove(sessionStorage, DIAGNOSTIC_PROGRESS_PREFIX + sessionId)

/**
 * A stable Idempotency-Key per (session, generation kind), so a reload — or
 * coming back through a different tab, or after the app/browser was closed
 * and reopened — while a roadmap/lesson generation job is in flight retries
 * the *same* request instead of enqueuing a duplicate (and, since generation
 * is billed, double-charging) job. localStorage, not sessionStorage: a
 * generation job outlives the tab it was started from (the backend keeps
 * running it after the tab closes — see RoadmapReviewPage), and the roadmap
 * library now links back into a still-generating session from any tab.
 */
export const getOrCreateGenerationKey = (sessionId: string, kind: string): string => {
  const storeKey = GENERATION_KEY_PREFIX + kind + '.' + sessionId
  const existing = safeGet(localStorage, storeKey)
  if (existing) return existing
  const fresh = crypto.randomUUID()
  safeSet(localStorage, storeKey, fresh)
  return fresh
}

export const clearGenerationKey = (sessionId: string, kind: string): void =>
  safeRemove(localStorage, GENERATION_KEY_PREFIX + kind + '.' + sessionId)

const FINAL_EXAM_TRACK_KEY = 'ta.finalExam.track'

/** The رشته chip last picked on the final exam page — a per-device convenience only.
 * `undefined` when the learner never picked one; `null` when they picked «همه». */
export const getFinalExamTrack = (): 'riazi' | 'tajrobi' | 'ensani' | null | undefined => {
  const v = safeGet(localStorage, FINAL_EXAM_TRACK_KEY)
  if (v === null) return undefined
  return v === 'riazi' || v === 'tajrobi' || v === 'ensani' ? v : null
}
export const saveFinalExamTrack = (t: 'riazi' | 'tajrobi' | 'ensani' | null): void =>
  safeSet(localStorage, FINAL_EXAM_TRACK_KEY, t ?? '')
