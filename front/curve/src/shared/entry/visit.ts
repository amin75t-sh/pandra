import { getStoreChannel } from '../../utils/storage'
import { BASE } from '../api/client'
import { trackEvent } from '../api/analyticsApi'

type Visit = { token: string; visit_id: string }
type Entry = 'send' | 'signin' | 'record' | 'feature' | 'deeplink'
type Event = 'home_viewed' | 'draft_started' | 'photo_selected' | 'action_requested' | 'auth_opened'

let current: Visit | undefined
let pending: Promise<Visit | undefined> | undefined
let bound: string | undefined
let host = false
let version = ''
const witnessed = new Set<string>()

function storedId(storage: Storage, key: string) {
  const id = storage.getItem(key) || crypto.randomUUID()
  storage.setItem(key, id)
  return id
}

// Analytics errors (including expired visit credentials) never invalidate auth.
function post(path: string, value: unknown, headers: Record<string, string> = {}) {
  return fetch(BASE + '/api/app/analytics/visits' + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify(value),
    signal: AbortSignal.timeout(8000),
  })
}

export function startVisit(appHost: boolean, build: string) {
  host = appHost
  version = build
  if (pending) return
  const visit = (async () => {
    const store = getStoreChannel()
    const channel = host
      ? store === 'myket' || store === 'bazaar'
        ? store
        : 'unknown'
      : window.matchMedia('(display-mode: browser)').matches
        ? 'web'
        : 'unknown'
    const response = await post('', {
      install_id: storedId(localStorage, 'pandra.install'),
      open_id: storedId(sessionStorage, 'pandra.open'),
      channel,
      version,
    })
    if (response.ok) return (await response.json()) as Visit
  })().catch(() => undefined)
  pending = visit
  void visit.then((v) => {
    if (pending === visit) current = v
  })
}

export function restartVisit() {
  pending = current = bound = undefined
  witnessed.clear()
  try {
    sessionStorage.removeItem('pandra.open')
  } catch {
    return
  }
  startVisit(host, version)
}

export function activeVisit() {
  return current
}

export function bindVisit(token: string) {
  if (bound === token) return
  bound = token
  void pending
    ?.then((v) => {
      if (v && v === current && bound === token)
        return post(
          '/bind',
          {},
          {
            'Visit-Token': v.token,
            Authorization: 'Bearer ' + token,
          },
        )
    })
    .catch(() => {})
}

export function trackEntry(type: Event, entry: Entry, input_kind?: 'text' | 'photo' | 'voice') {
  void pending
    ?.then((v) => {
      if (v && current === v)
        return post(
          '/events',
          {
            event_id: crypto.randomUUID(),
            type,
            entry,
            input_kind,
          },
          { 'Visit-Token': v.token },
        )
    })
    .catch(() => {})
}

export function witnessStep(message_id: string, question_id: string, step_id: string) {
  if (witnessed.has(message_id) || document.visibilityState !== 'visible') return
  witnessed.add(message_id)
  trackEvent('first_step_seen', { message_id, meta: { question_id, step_id } })
}
