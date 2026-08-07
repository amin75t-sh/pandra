import { createTheme } from '@mui/material/styles'
import { tokens } from './tokens'

const HEADING_FONT = '"Estedad Variable", "Vazirmatn Variable", "Vazirmatn", Tahoma, system-ui, sans-serif'

/**
 * "Ham-Zajr" theme — deep-green primary, navy secondary, mist canvas, white
 * surfaces; elevation removed at the component level (flat borders separate
 * surfaces instead of shadows). RTL + Vazirmatn.
 */
export const theme = createTheme({
  direction: 'rtl',
  palette: {
    mode: 'light',
    primary: {
      main: tokens.primary2,
      light: tokens.primary3,
      dark: tokens.primary1,
      contrastText: '#ffffff',
    },
    secondary: { main: tokens.secondary2, light: tokens.secondary3, dark: tokens.secondary1, contrastText: '#ffffff' },
    success: { main: tokens.success1, light: tokens.success2, contrastText: '#ffffff' },
    warning: { main: tokens.warning1, light: tokens.warning2, contrastText: tokens.neutral8 },
    error: { main: tokens.error1, light: tokens.error2, contrastText: '#ffffff' },
    info: { main: tokens.secondary2, contrastText: '#ffffff' },
    text: {
      primary: tokens.fg,
      secondary: tokens.muted,
    },
    background: {
      default: tokens.bg,
      paper: '#ffffff',
    },
    divider: tokens.border,
  },
  typography: {
    fontFamily:
      '"Vazirmatn Variable", "Vazirmatn", "IRANSansX", "Dana", Tahoma, system-ui, sans-serif',
    fontSize: 14,
    button: { textTransform: 'none', fontWeight: 700 },
    // Headings use Estedad; body text and buttons stay on Vazirmatn.
    h1: { fontFamily: HEADING_FONT, fontWeight: 800, letterSpacing: '-0.03em' },
    h2: { fontFamily: HEADING_FONT, fontWeight: 800, letterSpacing: '-0.02em' },
    h3: { fontFamily: HEADING_FONT, fontWeight: 800 },
    h4: { fontFamily: HEADING_FONT, fontWeight: 700 },
    h5: { fontFamily: HEADING_FONT, fontWeight: 700 },
    h6: { fontFamily: HEADING_FONT, fontWeight: 700 },
  },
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
