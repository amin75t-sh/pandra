import { useEffect } from 'react'

const APP_NAME = 'پاندرابات'

/**
 * Set the document title for the current screen.
 *
 * Every page owns its own title so browser history, tab labels and screen
 * readers announce something meaningful instead of one app-wide string. Pass
 * `null` while data is still loading to leave the previous title in place
 * rather than flashing a placeholder.
 */
export function useDocumentTitle(title: string | null): void {
  useEffect(() => {
    if (title === null) return
    const previous = document.title
    document.title = title ? `${title} — ${APP_NAME}` : APP_NAME
    return () => {
      document.title = previous
    }
  }, [title])
}
