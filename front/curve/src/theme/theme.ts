import { createTheme } from '@mui/material/styles'
import { tokens } from './tokens'
import { value } from './schemes'

/**
 * "Ham-Zajr" theme — two schemes from one Figma file: deep green on light,
 * blaze orange on dark. Elevation stays off at the component level (flat
 * borders separate surfaces instead of shadows). RTL throughout.
 *
 * MUI is told to key its own scheme off `data-theme`, the same attribute
 * ThemeVars.tsx and colorScheme.tsx use, so MUI's components and the app's own
 * `tokens.*` can never disagree about which scheme is showing.
 *
 * Typography is Vazirmatn only. The Figma type variables resolve to Vazirmatn
 * for every role including the bold display styles, so the previous Estedad
 * heading face had no design source and is gone (which also drops three woff2
 * subsets from the bundle).
 */
const FONT_STACK = '"Vazirmatn Variable", "Vazirmatn", "IRANSansX", "Dana", Tahoma, system-ui, sans-serif'

/** Palette for one scheme, resolved to real colours — MUI cannot use var(). */
const paletteFor = (scheme: 'light' | 'dark') => ({
  primary: {
    main: value('accent', scheme),
    light: value('primary3', scheme),
    dark: value('accentStrong', scheme),
    contrastText: value('accentOn', scheme),
  },
  // Figma's palette has no Secondary row, so there is no green/navy ramp to
  // point this at. It resolves to the muted accent rather than inventing a hue;
  // see docs/adr/0003.
  secondary: {
    main: value('accentMuted', scheme),
    light: value('accent', scheme),
    dark: value('accentStrong', scheme),
    contrastText: value('accentOn', scheme),
  },
  info: {
    main: value('accentMuted', scheme),
    contrastText: value('accentOn', scheme),
  },
  success: {
    main: value('success', scheme),
    light: value('successLight', scheme),
    contrastText: value('accentOn', scheme),
  },
  warning: {
    main: value('warning', scheme),
    light: value('warningLight', scheme),
    contrastText: value('neutral8', scheme),
  },
  error: {
    main: value('error', scheme),
    light: value('errorLight', scheme),
    contrastText: value('accentOn', scheme),
  },
  text: {
    primary: value('fg', scheme),
    secondary: value('muted', scheme),
  },
  background: {
    default: value('bg', scheme),
    paper: value('surface', scheme),
  },
  divider: value('border', scheme),
})

export const theme = createTheme({
  direction: 'rtl',
  cssVariables: {
    // Generates `[data-theme="light"]` / `[data-theme="dark"]` selectors, which
    // is the attribute colorScheme.tsx stamps on <html>.
    colorSchemeSelector: 'data-theme',
  },
  colorSchemes: {
    light: { palette: paletteFor('light') },
    dark: { palette: paletteFor('dark') },
  },
  typography: {
    fontFamily: FONT_STACK,
    fontSize: 14,
    // Figma sets button labels at lineHeight 100 — they are single-line by
    // design, so 1 is exact rather than tight.
    button: { textTransform: 'none', fontWeight: 700, lineHeight: 1 },
    // Body copy runs at 1.6 throughout the design (every exported paragraph),
    // against MUI's 1.5 default. Persian needs the extra leading anyway.
    body1: { lineHeight: 1.6 },
    body2: { lineHeight: 1.6 },
    // Weight 900 is in the Figma scale (Vazirmatn/Black) and is what the display
    // styles use; 800 covers the rest. Heading line-height is not specified in
    // the Figma type variables, so 1.2 is chosen to keep Persian descenders and
    // multi-line headings from clipping.
    h1: { fontFamily: FONT_STACK, fontWeight: 900, letterSpacing: '-0.03em', lineHeight: 1.2 },
    h2: { fontFamily: FONT_STACK, fontWeight: 900, letterSpacing: '-0.02em', lineHeight: 1.2 },
    h3: { fontFamily: FONT_STACK, fontWeight: 800, lineHeight: 1.2 },
    h4: { fontFamily: FONT_STACK, fontWeight: 800, lineHeight: 1.2 },
    h5: { fontFamily: FONT_STACK, fontWeight: 700, lineHeight: 1.25 },
    h6: { fontFamily: FONT_STACK, fontWeight: 700, lineHeight: 1.25 },
  },
  // Figma BR/md. The scale is 8 / 12 / 16 / 20 — see tokens.radii.
  shape: { borderRadius: tokens.radiusSm },
  components: {
    MuiButtonBase: {
      defaultProps: { disableRipple: true },
    },
    MuiPaper: {
      defaultProps: { elevation: 0 },
    },
    MuiCard: {
      defaultProps: { elevation: 0 },
      styleOverrides: { root: { border: `1px solid ${tokens.border}` } },
    },
  },
})
