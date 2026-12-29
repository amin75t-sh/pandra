export const BASE = import.meta.env?.VITE_API_BASE ?? 'http://localhost:8000'

/** Requests that outlive this are aborted, so a hung backend can't wedge a screen. */
const DEFAULT_TIMEOUT_MS = 30_000

/** The backend's `error.details` envelope. A 402 carries either
 * `{feature, scope, limit, used, resets_at}` (QUOTA_EXCEEDED) or `{feature}`
 * alone (PLAN_REQUIRED) — callers narrow on `code` before reading the rest. */
export interface ApiErrorDetails {
  feature?: string
  scope?: 'daily' | 'monthly' | 'credits'
  limit?: number | null
  used?: number
  resets_at?: string | null
  /** Bamboo per use of this feature, `null` when it can't be bought with
   *  bamboo. Present only for a learner without a subscription. */
  credit_price?: number | null
  credit_balance?: number
  /** The wall's plain-plan text, sent when `message` was rewritten to offer
   *  bamboo — what a client that cannot sell bamboo shows instead. */
  plan_message?: string
  [key: string]: unknown
}

/** Error carrying the backend's structured {code, message} envelope. */
export class ApiError extends Error {
  code: string
  status: number
  /** Whether retrying the exact same request could plausibly succeed. */
  retryable: boolean
  /** The backend's `error.details` — a 402 carries {feature, scope, limit, used, resets_at}. */
  details: ApiErrorDetails

  constructor(
    status: number,
    code: string,
    message: string,
    retryable = false,
    details: ApiErrorDetails = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.retryable = retryable
    this.details = details
  }
}

/**
 * Fired when any request comes back 401. The auth layer listens and clears the
 * session, so an expired token logs the user out once, from one place, instead
 * of every screen inventing its own handling.
 */
export const UNAUTHORIZED_EVENT = 'api:unauthorized'

/**
 * Fired when any request comes back 402. One listener opens the upgrade sheet,
 * so a spent quota is handled in one place rather than re-invented per screen —
 * the same shape as UNAUTHORIZED_EVENT above.
 */
export const PAYMENT_REQUIRED_EVENT = 'api:payment-required'

/** Payload carried by PAYMENT_REQUIRED_EVENT: the error code plus whatever
 * `error.details` the backend sent (see ApiErrorDetails). */
export interface PaymentRequiredDetail extends ApiErrorDetails {
  code?: string
  message?: string
}

/** A parsed `{error: {...}}` / `{detail: {...}}` envelope, pre-narrowed to the
 * fields PAYMENT_REQUIRED_EVENT cares about. */
export interface ErrorEnvelope {
  code?: string
  message?: string
  details?: ApiErrorDetails
}

/**
 * Build and fire PAYMENT_REQUIRED_EVENT from a parsed error envelope. Shared by
 * `apiFetch` and the tutor's manual SSE reader (which never passes through
 * `apiFetch`) so the two 402 call sites can't drift into different payload
 * shapes.
 */
export function dispatchPaymentRequired(err: ErrorEnvelope): void {
  window.dispatchEvent(
    new CustomEvent<PaymentRequiredDetail>(PAYMENT_REQUIRED_EVENT, {
      detail: { code: err.code, message: err.message, ...(err.details ?? {}) },
    }),
  )
}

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
  if (signal?.aborted) throw new ApiError(0, 'ABORTED', 'درخواست لغو شد.')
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
    | { error?: ErrorEnvelope; detail?: ErrorEnvelope }
    | null

  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
    // Most routes raise the app's APIError, serialized as {error: {...}}. A
    // few tutor routes (e.g. an unreadable image on POST /messages) raise a
    // raw fastapi.HTTPException(detail={code, message}) instead, which comes
    // back as {detail: {...}} — fall back to that shape too, so those
    // Persian messages aren't swallowed into the generic "خطایی رخ داد.".
    const err = data?.error ?? data?.detail ?? {}
    // A spent quota or an out-of-plan feature — one event so the upgrade
    // sheet is wired up once instead of re-invented per screen.
    if (res.status === 402) dispatchPaymentRequired(err)
    throw new ApiError(
      res.status,
      err.code ?? 'ERROR',
      err.message ?? 'خطایی رخ داد.',
      isRetryable(res.status),
      err.details ?? {},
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
