/**
 * Which colour scheme the app is showing, and how the learner changes it.
 *
 * Three settings, because "dark mode on/off" cannot express "follow my phone":
 * `system` (the default) leaves the CSS media query in charge, while `light` and
 * `dark` stamp `data-theme` on <html> to override it. That mirrors the cascade
 * set up in ThemeVars.tsx rather than duplicating the decision in JS.
 *
 * The stamp is applied in an effect, but the initial read happens during module
 * evaluation in index.html's inline script (see `applyStoredScheme`) so a dark
 * user never sees a white flash before React mounts.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'

export type SchemeSetting = 'system' | 'light' | 'dark'

const STORAGE_KEY = 'ta-color-scheme'

const isSetting = (v: unknown): v is SchemeSetting =>
  v === 'system' || v === 'light' || v === 'dark'

const prefersDark = (): boolean =>
  typeof window !== 'undefined' &&
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-color-scheme: dark)').matches

/** Reads the stored preference. Falls back to `system` when absent or corrupt. */
export function storedScheme(): SchemeSetting {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return isSetting(raw) ? raw : 'system'
  } catch {
    // Private-mode Safari throws on localStorage access rather than returning null.
    return 'system'
  }
}

/**
 * Stamps the *resolved* scheme on <html>. Always a concrete value, never
 * `system`: MUI keys its own palette off this attribute, so leaving it absent
 * under `system` would let MUI fall back to light while the CSS variables went
 * dark from the media query.
 */
export function applyScheme(setting: SchemeSetting): void {
  const resolved = setting === 'system' ? (prefersDark() ? 'dark' : 'light') : setting
  document.documentElement.setAttribute('data-theme', resolved)
}

interface ColorSchemeValue {
  /** What the learner chose. */
  setting: SchemeSetting
  /** What that currently resolves to, media query included. */
  resolved: 'light' | 'dark'
  setSetting: (next: SchemeSetting) => void
}

const ColorSchemeContext = createContext<ColorSchemeValue | null>(null)

export function ColorSchemeProvider({ children }: { children: ReactNode }) {
  const [setting, setSettingState] = useState<SchemeSetting>(storedScheme)
  const [systemDark, setSystemDark] = useState<boolean>(prefersDark)

  // `system` has to track the OS live, or the toggle's label goes stale the
  // moment the phone flips to night mode while the app is open.
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = (e: MediaQueryListEvent) => setSystemDark(e.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])

  // `systemDark` is in the deps on purpose: under the `system` setting the
  // stamped value has to change when the OS flips, and `setting` alone never does.
  useEffect(() => {
    applyScheme(setting)
  }, [setting, systemDark])

  const setSetting = useCallback((next: SchemeSetting) => {
    setSettingState(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // Preference simply doesn't persist; the session still honours it.
    }
  }, [])

  const value = useMemo<ColorSchemeValue>(
    () => ({
      setting,
      resolved: setting === 'system' ? (systemDark ? 'dark' : 'light') : setting,
      setSetting,
    }),
    [setting, systemDark, setSetting],
  )

  return <ColorSchemeContext.Provider value={value}>{children}</ColorSchemeContext.Provider>
}

export function useColorScheme(): ColorSchemeValue {
  const ctx = useContext(ColorSchemeContext)
  if (!ctx) throw new Error('useColorScheme must be used inside <ColorSchemeProvider>')
  return ctx
}
