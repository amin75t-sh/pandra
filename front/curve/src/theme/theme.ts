import { createTheme } from '@mui/material/styles'

/** MUI theme mirroring the "easy carve" design: RTL, blue primary, Vazirmatn. */
export const theme = createTheme({
  direction: 'rtl',
  palette: {
    primary: { main: '#1976d2', light: '#42a5f5', dark: '#1565c0' },
    secondary: { main: '#9c27b0', light: '#ba68c8' },
    warning: { main: '#ed6c02' },
    error: { main: '#d32f2f' },
    info: { main: '#0288d1' },
    background: { default: '#eceff3', paper: '#ffffff' },
  },
  typography: {
    fontFamily: '"Vazirmatn Variable", "Vazirmatn", system-ui, -apple-system, sans-serif',
    button: { textTransform: 'none', fontWeight: 600 },
    h1: { fontWeight: 500, fontSize: 26 },
  },
  shape: { borderRadius: 12 },
})
