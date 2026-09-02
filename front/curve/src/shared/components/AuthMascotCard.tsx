import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { IconButton } from './IconButton'
import { tokens } from '../../theme/tokens'
import loginMascot from '../../assets/img/authImg/login-mascot.png'

interface Props {
  onBack?: () => void
  children: ReactNode
  footer: ReactNode
}

export function AuthMascotCard({ onBack, children, footer }: Props) {
  return (
    <Box
      sx={{
        minHeight: '100dvh',
        bgcolor: tokens.bg,
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
        alignItems: 'center',
        position: 'relative',
      }}
    >
      {onBack && (
        <IconButton
          icon="back"
          aria-label="بازگشت"
          onClick={onBack}
          sx={{ position: 'absolute', top: 16, left: 16 }}
        />
      )}

      {/* Panda — the art has ~9.5px of transparent padding below the visible
          paws at this display width, so mb needs to eat through that before
          any real overlap starts; -16px lands the card's top edge right under
          the paw pads instead of leaving them floating above the card. */}
      <Box sx={{ mb: -2, zIndex: 2 }}>
        <Box
          component="img"
          src={loginMascot}
          alt=""
          sx={{
            width: 190,
            height: 'auto',
            display: 'block',
            userSelect: 'none',
          }}
        />
      </Box>

      {/* Card */}
      <Box
        sx={{
          width: 328,
          minHeight: 207,
          bgcolor: tokens.surfaceSunk,
          borderRadius: `${tokens.radiusLg}px`,
          p:2,
          boxSizing: 'border-box',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        {/* Title + Input — each page controls its own vertical rhythm via
            margins on its children, so this stays gap-free (a flex `gap`
            here would stack on top of those margins and double every
            spacer). */}
        <Box
          sx={{
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          {children}
        </Box>

        {/* Space above button */}
        <Box sx={{ mt: 2 }}>
          {footer}
        </Box>
      </Box>
    </Box>
  )
}