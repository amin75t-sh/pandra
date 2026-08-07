import type { ReactNode } from 'react'
import { Box, Typography, Button } from '@mui/material'
import { tokens } from '../../theme/tokens'

export interface SectionTitleProps {
  title: string
  /** Right-aligned muted meta (e.g. "۳ جلسه · ۶۰ دقیقه"). */
  meta?: ReactNode
  /** When present, renders as a small "همه" link on the inline-end side. */
  actionLabel?: string
  onAction?: () => void
}

/**
 * Inline section heading — `<h2> · meta · optional link`. Native, not
 * editorial; matches the design's `.section-title` rule (small, tight).
 */
export function SectionTitle({ title, meta, actionLabel, onAction }: SectionTitleProps) {
  return (
    <Box
      className="ta-section-title"
      sx={{
        display: 'flex',
        alignItems: 'baseline',
        justifyContent: 'space-between',
        m: '0 2px 10px',
      }}
    >
      <Typography component="h2" sx={{ m: 0, fontSize: 15, fontWeight: 700, letterSpacing: '-0.02em' }}>
        {title}
      </Typography>
      {actionLabel ? (
        <Button
          onClick={onAction}
          sx={{
            minWidth: 0,
            p: 0,
            color: tokens.tealDark,
            fontSize: 11,
            fontWeight: 700,
            textTransform: 'none',
            '&:hover': { background: 'transparent' },
          }}
        >
          {actionLabel}
        </Button>
      ) : (
        meta && (
          <Typography component="span" sx={{ color: tokens.muted, fontSize: 11 }}>
            {meta}
          </Typography>
        )
      )}
    </Box>
  )
}
