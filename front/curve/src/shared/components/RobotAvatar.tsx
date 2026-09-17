import { Box } from '@mui/material'
import { tokens } from '../../theme/tokens'
import pandaAvatar from '../../assets/mascot/panda-avatar.webp'

export interface RobotAvatarProps {
  /** Pixel size of the square tile; the icon scales to ~65% of it. */
  size?: number
  /** Override the rounded corner (design uses a few values per context). */
  radius?: number
}

/**
 * The AI Teacher mascot tile — aqua-soft square with the robot glyph.
 * Appears on roadmap "generate" CTA, insight cards, the tutor header, and
 * result recommendations.
 */
export function RobotAvatar({ size = 52, radius = 18 }: RobotAvatarProps) {
  return (
    <Box
      className="ta-robot"
      aria-hidden="true"
      sx={{
        width: size,
        height: size,
        borderRadius: `${radius}px`,
        display: 'grid',
        placeItems: 'center',
        backgroundColor: tokens.aquaSoft,
        border: `1px solid rgba(15, 118, 110, 0.15)`,
        color: tokens.accent,
      }}
    >
      <Box
        component="img"
        src={pandaAvatar}
        alt=""
        sx={{ width: size * 0.65, height: size * 0.65, objectFit: 'contain' }}
      />
    </Box>
  )
}
