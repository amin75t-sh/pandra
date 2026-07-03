import { Box, IconButton } from '@mui/material'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'

/** Screen top bar. In RTL the back arrow points right (arrow_forward). */
export function ScreenHeader({ onBack }: { onBack?: () => void }) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', px: 1, py: 1, minHeight: 48 }}>
      {onBack ? (
        <IconButton onClick={onBack} aria-label="بازگشت">
          <ArrowForwardIcon />
        </IconButton>
      ) : (
        <Box sx={{ width: 40 }} />
      )}
    </Box>
  )
}
