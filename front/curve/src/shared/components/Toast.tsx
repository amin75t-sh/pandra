import { createContext, useCallback, useContext, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { tokens } from '../../theme/tokens'

interface ToastValue {
  show: (message: string) => void
}

const ToastContext = createContext<ToastValue | null>(null)

/**
 * Flat dark toast — the design's `.toast`. Pinned just above the bottom nav,
 * auto-dismisses after ~1.7s. Any screen can fire it via `useToast().show(...)`
 * to mirror the source's `showToast(message)` helper.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [message, setMessage] = useState('')
  const [visible, setVisible] = useState(false)
  const timer = useRef<number | undefined>(undefined)

  const show = useCallback((msg: string) => {
    setMessage(msg)
    setVisible(true)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setVisible(false), 1700)
  }, [])

  return (
    <ToastContext.Provider value={{ show }}>
      {children}
      <Box
        className="ta-toast"
        role="status"
        sx={{
          position: 'fixed',
          insetInlineStart: '50%',
          bottom: '104px',
          transform: visible ? 'translate(-50%, 0)' : 'translate(-50%, 18px)',
          opacity: visible ? 1 : 0,
          pointerEvents: 'none',
          zIndex: 60,
          borderRadius: '14px',
          px: 1.75,
          py: 1.25,
          backgroundColor: tokens.fg,
          color: '#ffffff',
          fontSize: 11,
          transition: 'opacity .25s ease, transform .25s ease',
          whiteSpace: 'nowrap',
        }}
      >
        {message}
      </Box>
    </ToastContext.Provider>
  )
}

export function useToast(): ToastValue {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used inside <ToastProvider>')
  return ctx
}
