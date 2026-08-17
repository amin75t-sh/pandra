/**
 * Emits the `--ta-*` custom properties that every token in tokens.ts points at.
 *
 * Three states, in cascade order:
 *
 *   :root                                    light scheme (the default)
 *   @media dark + :root:not([data-theme])     dark, before JS has stamped anything
 *   :root[data-theme="dark"]                  dark, once the app has resolved it
 *
 * colorScheme.tsx always stamps the *resolved* scheme, so in steady state the
 * attribute decides and the media query is dormant. The media branch exists for
 * the first paint — it keeps a dark-phone user from seeing a white flash before
 * React mounts — which is why it is guarded on the attribute being absent
 * entirely rather than on a particular value.
 *
 * Both overrides redefine only variables; no component styles live here. That is
 * what keeps a colour from being defined solely inside a media query — the
 * classic bug where one scheme's text lands on the other scheme's ground.
 *
 * Written through MUI's <GlobalStyles> rather than a .css file so the values
 * come from schemes.ts and cannot drift out of sync with the palette.
 */
import GlobalStyles from '@mui/material/GlobalStyles'
import { schemeVars } from './schemes'

const light = schemeVars('light')
const dark = schemeVars('dark')

export function ThemeVars() {
  return (
    <GlobalStyles
      styles={{
        ':root': {
          ...light,
          colorScheme: 'light',
        },
        '@media (prefers-color-scheme: dark)': {
          ':root:not([data-theme])': {
            ...dark,
            colorScheme: 'dark',
          },
        },
        ':root[data-theme="dark"]': {
          ...dark,
          colorScheme: 'dark',
        },
      }}
    />
  )
}
