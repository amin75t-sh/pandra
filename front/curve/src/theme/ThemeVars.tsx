/**
 * Emits the `--ta-*` custom properties that every token in tokens.ts points at.
 *
 * The application is intentionally light-only. Variables are emitted once at
 * `:root`, so neither operating-system preferences nor stored attributes can
 * change the palette.
 */
import GlobalStyles from '@mui/material/GlobalStyles'
import { schemeVars } from './schemes'

const light = schemeVars()

export function ThemeVars() {
  return (
    <GlobalStyles
      styles={{
        ':root': {
          ...light,
          colorScheme: 'light',
        },
      }}
    />
  )
}
