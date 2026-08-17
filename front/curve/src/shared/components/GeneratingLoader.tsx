import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { RobotAvatar } from './RobotAvatar'

export interface GeneratingLoaderProps {
  /** The headline shown while the AI works, e.g. "در حال ساخت درس از روی کتاب". */
  title: string
  /** Optional supporting line, e.g. "چند لحظه صبر کن". */
  subtitle?: string
  /** Number of shimmer skeleton bars (defaults to 3). */
  lines?: number
}

const BAR_WIDTHS = ['92%', '76%', '84%', '62%']

/**
 * Branded "the AI is generating this from the textbook" state. Used wherever an
 * LLM call produces on-screen content (lesson, quiz, roadmap, chat scope) so a
 * wait always reads as intentional and on-brand — a breathing mascot over
 * shimmering lines that stand in for the text being written — never a blank
 * screen or a bare spinner. All copy renders in Vazirmatn via Typography.
 */
export function GeneratingLoader({ title, subtitle, lines = 3 }: GeneratingLoaderProps) {
  return (
    <Box
      role="status"
      aria-live="polite"
      aria-label={title}
      sx={{ mt: '44px', display: 'grid', justifyItems: 'center', gap: '18px', px: '20px' }}
    >
      {/* Breathing mascot with a radiating teal halo */}
      <Box sx={{ position: 'relative', display: 'grid', placeItems: 'center' }}>
        <Box
          aria-hidden="true"
          sx={{
            position: 'absolute',
            width: 56,
            height: 56,
            borderRadius: '50%',
            border: `2px solid ${tokens.teal}`,
            animation: 'ta-halo 1.9s ease-out infinite',
          }}
        />
        <Box sx={{ animation: 'ta-pulse 1.9s ease-in-out infinite' }}>
          <RobotAvatar size={56} radius={18} />
        </Box>
      </Box>

      <Box sx={{ textAlign: 'center', display: 'grid', gap: '5px' }}>
        <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{title}</Typography>
        {subtitle && (
          <Typography sx={{ fontSize: 12, color: tokens.muted, lineHeight: 1.9 }}>{subtitle}</Typography>
        )}
      </Box>

      {/* Shimmer skeleton lines — stand in for the text being written */}
      <Box aria-hidden="true" sx={{ width: '100%', maxWidth: 320, display: 'grid', gap: '10px', mt: '2px' }}>
        {Array.from({ length: lines }).map((_, i) => (
          <Box
            key={i}
            sx={{
              height: 12,
              width: BAR_WIDTHS[i % BAR_WIDTHS.length],
              borderRadius: '99px',
              backgroundColor: tokens.aquaSoft,
              backgroundImage: `linear-gradient(90deg, ${tokens.aquaSoft} 0%, ${tokens.aquaPale} 25%, ${tokens.surface} 45%, ${tokens.aquaPale} 65%, ${tokens.aquaSoft} 90%)`,
              backgroundSize: '200% 100%',
              animation: 'ta-shimmer 1.5s linear infinite',
              animationDelay: `${i * 0.16}s`,
            }}
          />
        ))}
      </Box>
    </Box>
  )
}
