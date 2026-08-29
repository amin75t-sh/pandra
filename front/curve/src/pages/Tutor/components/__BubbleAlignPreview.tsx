import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'

export function BubbleAlignPreview() {
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: '12px', p: '16px', maxWidth: 400 }}>
      <Box sx={{ alignSelf: 'flex-start', p: '10px', backgroundColor: '#ddd' }}>
        <Typography>flex-start (should this be AI/left?)</Typography>
      </Box>
      <Box sx={{ alignSelf: 'flex-end', p: '10px', backgroundColor: tokens.primary2, color: '#fff' }}>
        <Typography>flex-end (should this be user/right?)</Typography>
      </Box>
    </Box>
  )
}
