import { Box, IconButton } from '@mui/material'
import { AppIcon } from '../icons/AppIcon'
import { iconSize } from '../../theme/tokens'

/** Screen top bar. In RTL the back arrow points right — the `back` glyph. */
export function ScreenHeader({ onBack }: { onBack?: () => void }) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', px: 1, py: 1, minHeight: 48 }}>
      {onBack ? (
        <IconButton onClick={onBack} aria-label="بازگشت">
          <AppIcon name="back" sx={{ '& svg': { width: iconSize.md, height: iconSize.md } }} />
        </IconButton>
      ) : (
        <Box sx={{ width: 40 }} />
      )}
    </Box>
  )
}
