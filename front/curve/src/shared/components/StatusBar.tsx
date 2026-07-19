import { Box } from '@mui/material'
import { tokens } from '../../theme/tokens'

/**
 * The iOS status bar — 9:41 + signal/wifi/battery glyphs. Decorative; the
 * real status bar belongs to the device/PWA shell. Matches `.status-bar`.
 */
export function StatusBar() {
  return (
    <Box
      className="ta-status-bar"
      aria-hidden="true"
      dir="ltr"
      sx={{
        height: 44,
        px: '8px',
        py: 0,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        fontSize: 13,
        fontWeight: 700,
        letterSpacing: '-0.01em',
        color: tokens.fg,
      }}
    >
      <Box className="ta-sb-time" sx={{ fontVariantNumeric: 'tabular-nums' }}>
        9:41
      </Box>
      <Box className="ta-sb-glyphs" sx={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
        {/* signal */}
        <Box
          component="svg"
          viewBox="0 0 18 12"
          sx={{ width: 17, height: 12 }}
          fill="currentColor"
        >
          <rect x="0" y="8" width="3" height="4" rx="1" />
          <rect x="5" y="5" width="3" height="7" rx="1" />
          <rect x="10" y="2" width="3" height="10" rx="1" />
          <rect x="15" y="0" width="3" height="12" rx="1" opacity=".3" />
        </Box>
        {/* wifi */}
        <Box component="svg" viewBox="0 0 18 12" sx={{ width: 17, height: 12 }} fill="currentColor">
          <path d="M9 11 1.5 4a10.5 10.5 0 0 1 15 0z" opacity=".95" />
        </Box>
        {/* battery */}
        <Box component="svg" viewBox="0 0 18 12" sx={{ width: 17, height: 12 }} fill="none" stroke="currentColor">
          <rect x=".6" y="1.6" width="14" height="8.8" rx="2.4" opacity=".4" />
          <rect x="2.2" y="3.2" width="9.5" height="5.6" rx="1.2" fill="currentColor" stroke="none" />
          <path d="M16.4 4.6v2.8" strokeWidth={1.6} strokeLinecap="round" opacity=".4" />
        </Box>
      </Box>
    </Box>
  )
}
