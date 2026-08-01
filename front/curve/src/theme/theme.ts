import { createTheme } from '@mui/material/styles'
import { tokens } from './tokens'

const HEADING_FONT = '"Estedad Variable", "Vazirmatn Variable", "Vazirmatn", Tahoma, system-ui, sans-serif'

/**
 * "Calm Teal" theme — mirrors `desin/app-ta/styles.css`. Deep-teal primary,
 * mist canvas, white surfaces; elevation removed at the component level
 * (flat borders separate surfaces instead of shadows). RTL + Vazirmatn.
 */
export const theme = createTheme({
  direction: 'rtl',
  palette: {
    mode: 'light',
    primary: {
      main: '#0f766e',
      light: '#2dd4bf',
      dark: '#0b5f59',
      contrastText: '#ffffff',
    },
    secondary: { main: tokens.amber, dark: '#d97706', contrastText: '#ffffff' },
    success: { main: '#16a34a', contrastText: '#ffffff' },
    warning: { main: tokens.amber, contrastText: '#ffffff' },
    error: { main: tokens.coral, dark: '#dc2626', contrastText: '#ffffff' },
    info: { main: '#0f766e', contrastText: '#ffffff' },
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
