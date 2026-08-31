import type { ReactNode } from 'react'
import { CacheProvider } from '@emotion/react'
import { ThemeProvider, CssBaseline } from '@mui/material'
import { rtlCache } from '../theme/rtlCache'
import { theme } from '../theme/theme'
import { ThemeVars } from '../theme/ThemeVars'
import { AuthProvider } from '../shared/context/AuthProvider'
import { ToastProvider } from '../shared/components/Toast'
import { ProgressProvider } from '../shared/context/ProgressProvider'

/**
 * App-wide providers: RTL emotion cache, MUI theme, the `--ta-*` scheme
 * variables, auth state, and toast.
 *
 * ThemeVars sits inside ThemeProvider (it renders through MUI's GlobalStyles)
 * but outside everything else, so the variables exist before any component
 * reads a token from them.
 */
export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <CacheProvider value={rtlCache}>
      <ThemeProvider theme={theme}>
        <ThemeVars />
        <CssBaseline />
        <AuthProvider>
          <ToastProvider>
            <ProgressProvider>{children}</ProgressProvider>
          </ToastProvider>
        </AuthProvider>
      </ThemeProvider>
    </CacheProvider>
  )
}
