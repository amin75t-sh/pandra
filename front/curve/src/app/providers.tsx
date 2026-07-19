import type { ReactNode } from 'react'
import { CacheProvider } from '@emotion/react'
import { ThemeProvider, CssBaseline } from '@mui/material'
import { rtlCache } from '../theme/rtlCache'
import { theme } from '../theme/theme'
import { AuthProvider } from '../shared/context/AuthProvider'
import { ToastProvider } from '../shared/components/Toast'

/** App-wide providers: RTL emotion cache, MUI theme, auth state, and toast. */
export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <CacheProvider value={rtlCache}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        <AuthProvider>
          <ToastProvider>{children}</ToastProvider>
        </AuthProvider>
      </ThemeProvider>
    </CacheProvider>
  )
}
