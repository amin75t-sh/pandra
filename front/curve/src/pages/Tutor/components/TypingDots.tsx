import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'

/** Three-dot 'typing' indicator shown in an AI bubble before the first token. */
export function TypingDots() {
  return (
    <Box aria-label="در حال نوشتن" sx={{ display: 'inline-flex', gap: '4px', py: '4px' }}>
      {[0, 1, 2].map((i) => (
        <Box
          key={i}
          sx={{
            width: 7,
            height: 7,
            borderRadius: '50%',
            backgroundColor: tokens.teal,
            animation: 'ta-typing 1s infinite ease-in-out',
            animationDelay: `${i * 0.15}s`,
            '@keyframes ta-typing': {
              '0%,80%,100%': { opacity: 0.3, transform: 'translateY(0)' },
              '40%': { opacity: 1, transform: 'translateY(-3px)' },
            },
          }}
        />
      ))}
    </Box>
  )
}
