import type { ReactNode } from 'react'
import { Box } from '@mui/material'
import { tokens } from '../../theme/tokens'

export interface ProgressRingProps {
  /** 0–100 completion. */
  value: number
  /** Outer pixel diameter. */
  size?: number
  /** Stroke width in px. */
  stroke?: number
  /** Track color (defaults to aquaSoft). */
  trackColor?: string
  /** Filled arc color (defaults to primary teal). */
  color?: string
  /** Center content (the big number + label). */
  children?: ReactNode
}

/**
 * SVG stroke ring with an animated filled arc — `.day-ring` / `.goal-ring` /
 * `.avatar-ring` share this geometry. The fill grows from the top and rotates
 * clockwise via the `ta-ring` keyframe in `animations.css`.
 */
export function ProgressRing({
  value,
  size = 84,
  stroke = 8,
  trackColor = tokens.aquaSoft,
  color = tokens.teal,
  children,
}: ProgressRingProps) {
  const clamped = Math.max(0, Math.min(100, value))
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  // CSS var drives the dashoffset so the keyframe can animate from empty.
  const offset = c - (c * clamped) / 100

  return (
    <Box
      className="ta-ring"
      sx={{
        position: 'relative',
        width: size,
        height: size,
        '--ta-circ': c,
        '--ta-offset': offset,
      }}
    >
      <Box
        component="svg"
        viewBox={`0 0 ${size} ${size}`}
        sx={{ width: '100%', height: '100%', transform: 'rotate(-90deg)', display: 'block' }}
        aria-hidden="true"
      >
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={trackColor}
          strokeWidth={stroke}
          strokeLinecap="round"
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={offset}
          style={{ animation: 'ta-ring 1s ease both' }}
        />
      </Box>
      {children && (
        <Box
          className="ta-ring-copy"
          sx={{
            position: 'absolute',
            inset: 0,
            display: 'grid',
            placeItems: 'center',
            textAlign: 'center',
          }}
        >
          {children}
        </Box>
      )}
    </Box>
  )
}
