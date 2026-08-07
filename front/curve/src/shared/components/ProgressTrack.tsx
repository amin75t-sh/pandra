import { Box } from '@mui/material'
import { tokens } from '../../theme/tokens'

export interface ProgressTrackProps {
  /** 0–100 fill percentage. */
  value: number
  /** Override the fill color (success green for completed roadmaps). */
  color?: string
  /** Margin-top/bottom in px when embedded with a label row. */
  my?: number | string
}

/**
 * The 7px pill progress bar — `.progress-track` / `.progress-fill`.
 * The fill is anchored at inline-start, so it grows from the right in RTL.
 * Animated via the `grow` keyframe in `animations.css`.
 */
export function ProgressTrack({ value, color = tokens.teal, my = 0 }: ProgressTrackProps) {
  const clamped = Math.max(0, Math.min(100, value))
  return (
    <Box
      className="ta-progress-track"
      sx={{
        height: 7,
        position: 'relative',
        my,
        borderRadius: '99px',
        backgroundColor: tokens.aquaSoft,
        overflow: 'hidden',
      }}
    >
      <Box
        className="ta-progress-fill"
        sx={{
          position: 'absolute',
          insetBlock: 0,
          insetInlineStart: 0,
          width: `${clamped}%`,
          borderRadius: 'inherit',
          backgroundColor: color,
          transformOrigin: '100% 50%',
          animation: 'ta-grow .7s ease both',
        }}
      />
    </Box>
  )
}
