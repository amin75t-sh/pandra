import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../api/client'

export interface AsyncResource<T> {
  data: T | null
  loading: boolean
  /** Persian, user-safe. Null when the last load succeeded. */
  error: string | null
  /** Re-run the loader — wire this to a retry button. */
  reload: () => Promise<void>
  /** Patch the loaded value locally (optimistic updates, undo). */
  setData: (updater: T | ((prev: T | null) => T | null)) => void
}

/**
 * Load an async resource with consistent loading/error/retry semantics.
 *
 * Every screen used to hand-roll this and they disagreed: some swallowed the
 * error, some left a spinner up forever, none offered a retry. Results from a
 * superseded call are discarded, so a fast reload can't be overwritten by a
 * slower in-flight response.
 */
export function useAsync<T>(
  loader: () => Promise<T>,
  { fallbackMessage = 'دریافت اطلاعات ناموفق بود.', enabled = true } = {},
): AsyncResource<T> {
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(enabled)
  const [error, setError] = useState<string | null>(null)
  // Bumped on every run; a response whose id is stale is ignored.
  const runId = useRef(0)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const reload = useCallback(async () => {
    const id = ++runId.current
    setLoading(true)
    setError(null)
    try {
      const result = await loader()
      if (mounted.current && id === runId.current) setData(result)
    } catch (e) {
      if (mounted.current && id === runId.current) setError(errorMessage(e, fallbackMessage))
    } finally {
      if (mounted.current && id === runId.current) setLoading(false)
    }
  }, [loader, fallbackMessage])

  useEffect(() => {
    if (enabled) void reload()
  }, [enabled, reload])

  return { data, loading, error, reload, setData }
}
