import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { tokens } from '../../theme/tokens'

export interface ToastAction {
  /** Button copy, e.g. «تلاش دوباره» or «بازگردانی». */
  label: string
  onAction: () => void
}

export interface ToastOptions extends Partial<ToastAction> {
  /** Override the auto-dismiss delay. Actionable toasts get longer by default. */
  durationMs?: number
}

interface ToastValue {
  show: (message: string, options?: ToastOptions) => void
  /** Convenience: a failure with a «تلاش دوباره» button wired to `onRetry`. */
  showRetry: (message: string, onRetry: () => void) => void
  /** Convenience: a confirmation with a «بازگردانی» button wired to `onUndo`. */
  showUndo: (message: string, onUndo: () => void) => void
}

const ToastContext = createContext<ToastValue | null>(null)

const PLAIN_DURATION_MS = 1700
/** Actionable toasts stay up long enough to actually be pressed. */
const ACTION_DURATION_MS = 6000

interface ToastState {
  message: string
  action?: ToastAction
}

/**
 * Flat dark toast — the design's `.toast`. Pinned just above the bottom nav and
 * auto-dismissing, but it can also carry a single action button: a failed load
 * offers «تلاش دوباره», a destructive change offers «بازگردانی».
 *
 * Only an actionable toast accepts pointer events; a plain one stays
 * click-through so it never blocks the UI underneath.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ToastState>({ message: '' })
  const [visible, setVisible] = useState(false)
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => () => window.clearTimeout(timer.current), [])

  const show = useCallback((message: string, options?: ToastOptions) => {
    const action =
      options?.label && options.onAction
        ? { label: options.label, onAction: options.onAction }
        : undefined
    setToast({ message, action })
    setVisible(true)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(
      () => setVisible(false),
      options?.durationMs ?? (action ? ACTION_DURATION_MS : PLAIN_DURATION_MS),
    )
  }, [])

  const showRetry = useCallback(
    (message: string, onRetry: () => void) =>
      show(message, { label: 'تلاش دوباره', onAction: onRetry }),
    [show],
  )

  const showUndo = useCallback(
    (message: string, onUndo: () => void) =>
      show(message, { label: 'بازگردانی', onAction: onUndo }),
    [show],
  )

  function runAction() {
    // Dismiss first so the action's own toast (if any) isn't instantly replaced.
    window.clearTimeout(timer.current)
    setVisible(false)
    toast.action?.onAction()
  }

  // `show`/`showRetry`/`showUndo` are each `useCallback`-memoized, but a plain
  // object literal here would still be a fresh reference on every render,
  // making the context value churn and re-trigger any effect that lists
  // `useToast()`'s return value as a dependency (e.g. a fetch-on-mount effect
  // that unintentionally refires whenever an unrelated toast shows). Memoize
  // it so the value is referentially stable across renders.
  const value = useMemo(() => ({ show, showRetry, showUndo }), [show, showRetry, showUndo])

  return (
    <ToastContext.Provider value={value}>
      {children}
      <Box
        className="ta-toast"
        role="status"
        aria-live="polite"
        sx={{
          position: 'fixed',
          insetInlineStart: '50%',
          bottom: '104px',
          transform: visible ? 'translate(-50%, 0)' : 'translate(-50%, 18px)',
          opacity: visible ? 1 : 0,
          // Only grab pointer events when there's something to press, and only
          // while actually visible.
          pointerEvents: visible && toast.action ? 'auto' : 'none',
          zIndex: 60,
          display: 'flex',
          alignItems: 'center',
          gap: '12px',
          maxWidth: 'min(100% - 32px, 380px)',
          borderRadius: '14px',
          px: 1.75,
          py: 1.25,
          backgroundColor: tokens.surfaceInverse,
          color: tokens.onSurfaceInverse,
          fontSize: 11,
          transition: 'opacity .25s ease, transform .25s ease',
        }}
      >
        <Box component="span" sx={{ minWidth: 0 }}>
          {toast.message}
        </Box>
        {toast.action && (
          <Box
            component="button"
            type="button"
            onClick={runAction}
            sx={{
              flex: 'none',
              border: 0,
              borderRadius: '9px',
              px: '10px',
              py: '5px',
              backgroundColor: tokens.inverseScrim,
              color: tokens.onSurfaceInverse,
              fontFamily: 'inherit',
              fontSize: 11,
              fontWeight: 700,
              cursor: 'pointer',
              '&:hover': { backgroundColor: tokens.inverseScrimHover },
              '&:focus-visible': { outline: `2px solid ${tokens.onSurfaceInverse}`, outlineOffset: 2 },
            }}
          >
            {toast.action.label}
          </Box>
        )}
      </Box>
    </ToastContext.Provider>
  )
}

export function useToast(): ToastValue {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used inside <ToastProvider>')
  return ctx
}
