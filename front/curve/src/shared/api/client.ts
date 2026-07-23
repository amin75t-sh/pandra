export const BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'

/** Error carrying the backend's structured {code, message} envelope. */
export class ApiError extends Error {
  code: string
  status: number
  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/** Thin fetch wrapper: JSON in/out, unwraps the backend error shape. */
export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  let res: Response
  try {
    res = await fetch(BASE + path, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers ?? {}) },
    })
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', 'ارتباط با سرور برقرار نشد.')
  }

  const text = await res.text()
  const data = text ? JSON.parse(text) : null
  if (!res.ok) {
    const err = data?.error ?? {}
    throw new ApiError(res.status, err.code ?? 'ERROR', err.message ?? 'خطایی رخ داد.')
  }
  return data as T
}
