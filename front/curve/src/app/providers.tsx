import type { ReactNode } from 'react'
import { CacheProvider } from '@emotion/react'
import { ThemeProvider, CssBaseline } from '@mui/material'
import { rtlCache } from '../theme/rtlCache'
import { theme } from '../theme/theme'
import { ThemeVars } from '../theme/ThemeVars'
import { EntryProvider } from '../shared/entry/EntryProvider'
import { AuthProvider } from '../shared/context/AuthProvider'
import { ToastProvider } from '../shared/components/Toast'
import { ProgressProvider } from '../shared/context/ProgressProvider'
import { UpgradeSheet } from './components/UpgradeSheet'
import { AppUpdateSheet } from './components/AppUpdateSheet'

/**
 * App-wide providers: RTL emotion cache, MUI theme, the `--ta-*` scheme
 * variables, auth state, toast, and the upgrade sheet.
 *
 * ThemeVars sits inside ThemeProvider (it renders through MUI's GlobalStyles)
 * but outside everything else, so the variables exist before any component
 * reads a token from them.
 *
 * `UpgradeSheet` mounts once here, next to the 401 handling in
 * `AuthProvider` — the same "one place, not per-screen" treatment for a 402.
 * `AppUpdateSheet` gets the same treatment for a new deploy, and stacks above
 * it: a forced update outranks a paywall.
 */
export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <CacheProvider value={rtlCache}>
      <ThemeProvider theme={theme}>
        <ThemeVars />
        <CssBaseline />
        <AuthProvider>
          <ToastProvider>
            <EntryProvider><ProgressProvider>{children}</ProgressProvider></EntryProvider>
            <UpgradeSheet />
            <AppUpdateSheet />
          </ToastProvider>
        </AuthProvider>
      </ThemeProvider>
    </CacheProvider>
  )
}
