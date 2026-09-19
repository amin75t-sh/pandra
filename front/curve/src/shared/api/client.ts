export const BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'

/** Requests that outlive this are aborted, so a hung backend can't wedge a screen. */
const DEFAULT_TIMEOUT_MS = 30_000

/** Error carrying the backend's structured {code, message} envelope. */
export class ApiError extends Error {
  code: string
  status: number
  /** Whether retrying the exact same request could plausibly succeed. */
  retryable: boolean

  constructor(status: number, code: string, message: string, retryable = false) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.retryable = retryable
  }
}

/**
 * Fired when any request comes back 401. The auth layer listens and clears the
 * session, so an expired token logs the user out once, from one place, instead
 * of every screen inventing its own handling.
 */
export const UNAUTHORIZED_EVENT = 'api:unauthorized'

export interface ApiOptions extends RequestInit {
  /** Abort after this many ms. Defaults to 30s. */
  timeoutMs?: number
}

/** A body is only JSON if the server says so — an HTML error page is not. */
function parseBody(text: string, contentType: string | null): unknown {
  if (!text) return null
  if (contentType && !contentType.includes('json')) return null
  try {
    return JSON.parse(text)
  } catch {
    // A JSON content-type with an unparseable body means the response is
    // truncated or the server is misbehaving; treat it as "no data" rather than
    // letting a SyntaxError escape as an unhandled crash.
    return null
  }
}

/** 5xx and network failures are transient; 4xx are the caller's fault. */
function isRetryable(status: number): boolean {
  return status === 0 || status === 408 || status === 429 || status >= 500
}

/**
 * Thin fetch wrapper: JSON in/out, unwraps the backend error shape.
 *
 * Every failure path lands on an `ApiError` with a Persian message — including
 * timeouts, non-JSON error pages, and network drops — so no caller has to guard
 * against a raw `TypeError` or `SyntaxError`.
 */
export async function apiFetch<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, signal, ...init } = options
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  // Honour a caller-supplied signal alongside our timeout.
  signal?.addEventListener('abort', () => controller.abort(), { once: true })

  let res: Response
  try {
    res = await fetch(BASE + path, {
      ...init,
      signal: controller.signal,
      headers: { 'Content-Type': 'application/json', ...(init.headers ?? {}) },
    })
  } catch (e) {
    // A caller-initiated abort is not an error the UI should announce.
    if (signal?.aborted) throw new ApiError(0, 'ABORTED', 'درخواست لغو شد.')
    if (e instanceof DOMException && e.name === 'AbortError') {
      throw new ApiError(0, 'TIMEOUT', 'پاسخی از سرور دریافت نشد. دوباره تلاش کن.', true)
    }
    throw new ApiError(0, 'NETWORK_ERROR', 'ارتباط با سرور برقرار نشد.', true)
  } finally {
    window.clearTimeout(timer)
  }

  const text = await res.text()
  const data = parseBody(text, res.headers.get('content-type')) as
    | { error?: { code?: string; message?: string }; detail?: { code?: string; message?: string } }
    | null

  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
    // Most routes raise the app's APIError, serialized as {error: {...}}. A
    // few tutor routes (e.g. an unreadable image on POST /messages) raise a
    // raw fastapi.HTTPException(detail={code, message}) instead, which comes
    // back as {detail: {...}} — fall back to that shape too, so those
    // Persian messages aren't swallowed into the generic "خطایی رخ داد.".
    const err = data?.error ?? data?.detail ?? {}
    throw new ApiError(
      res.status,
      err.code ?? 'ERROR',
      err.message ?? 'خطایی رخ داد.',
      isRetryable(res.status),
    )
  }
  return data as T
}

/**
 * Run an idempotent request with bounded retries and exponential backoff.
 *
 * Only retries what `ApiError.retryable` marks as transient, so a 400 or a 404
 * fails immediately instead of being hammered three times.
 */
export async function apiRetry<T>(fn: () => Promise<T>, attempts = 3): Promise<T> {
  let lastError: unknown
  for (let i = 0; i < attempts; i++) {
    try {
      return await fn()
    } catch (e) {
      lastError = e
      if (!(e instanceof ApiError) || !e.retryable || i === attempts - 1) throw e
      await new Promise((r) => setTimeout(r, 400 * 2 ** i))
    }
  }
  throw lastError
}

/** Narrow any thrown value to a Persian message safe to show the user. */
export const errorMessage = (e: unknown, fallback = 'خطایی رخ داد.'): string =>
  e instanceof ApiError ? e.message : fallback
