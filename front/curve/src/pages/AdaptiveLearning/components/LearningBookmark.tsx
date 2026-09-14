import { Box } from '@mui/material'
import { tokens, radii } from '../../../theme/tokens'
import type { LearningNodeState } from '../../../shared/types/adaptiveLearning'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { AppIcon } from '../../../shared/icons/AppIcon'
import type { IconName } from '../../../shared/icons/AppIcon'

export type { LearningNodeState }

// `glyph` is the icon colour on the solid `color` disc. White only reads on the
// darker states — on the gold active and grey locked discs it drops well below
// 3:1, so those take the foreground colour instead.
const STATE_META: Record<LearningNodeState, { color: string; soft: string; glyph: string; icon: IconName; label: string }> = {
  locked: { color: tokens.learningLocked, soft: tokens.learningLockedSoft, glyph: tokens.fg, icon: 'lock', label: 'قفل' },
  active: { color: tokens.learningActive, soft: tokens.learningActiveSoft, glyph: tokens.fg, icon: 'play', label: 'گام فعلی' },
  complete: { color: tokens.learningComplete, soft: tokens.learningCompleteSoft, glyph: tokens.accentOn, icon: 'check', label: 'کامل شد' },
  review: { color: tokens.learningReview, soft: tokens.learningReviewSoft, glyph: tokens.accentOn, icon: 'target', label: 'نیاز به مرور' },
}

interface Props {
  state: LearningNodeState
  label: string
  /** Remedial (adaptation-inserted) nodes get a distinct badge, not just color. */
  remedial?: boolean
  compact?: boolean
}

/**
 * A roadmap step's state — icon + color + text, never color alone (so it
 * reads under any color-vision deficiency). Used both as the compact mobile
 * top bookmark and as a row in the desktop-equivalent roadmap column.
 */
export function LearningBookmark({ state, label, remedial, compact }: Props) {
  const meta = STATE_META[state]
  const disc = compact ? 20 : 24
  return (
    <Box
      aria-current={state === 'active' ? 'step' : undefined}
      sx={{
        position: 'relative',
        display: 'flex',
        alignItems: 'center',
        gap: '8px',
        minHeight: compact ? 40 : tokens.tap,
        px: compact ? '8px' : '12px',
        borderRadius: `${compact ? radii.md : radii.lg}px`,
        backgroundColor: meta.soft,
        border: `1px solid ${meta.color}`,
        opacity: state === 'locked' ? 0.72 : 1,
      }}
    >
      <Box
        aria-hidden="true"
        sx={{
          width: disc,
          height: disc,
          flex: 'none',
          borderRadius: '50%',
          backgroundColor: meta.color,
          color: meta.glyph,
          display: 'grid',
          placeItems: 'center',
        }}
      >
        <AppIcon name={meta.icon} sx={{ '& svg': { width: disc - 8, height: disc - 8 } }} />
      </Box>
      <Box component="span" sx={visuallyHidden}>{meta.label}:</Box>
      <MarkdownText
        component="span"
        variant="inline"
        sx={{
          flex: 1,
          fontSize: compact ? 12 : 13,
          fontWeight: 700,
          lineHeight: 1.6,
          minWidth: 0,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}
      >
        {label}
      </MarkdownText>
      {remedial && (
        <Box
          component="span"
          sx={{
            flex: 'none',
            fontSize: 11,
            fontWeight: 700,
            px: '8px',
            py: '2px',
            borderRadius: '99px',
            backgroundColor: tokens.errorSoft,
            color: tokens.error,
          }}
        >
          جبرانی
        </Box>
      )}
    </Box>
  )
}

const visuallyHidden = {
  position: 'absolute',
  width: 1,
  height: 1,
  m: '-1px',
  p: 0,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
  whiteSpace: 'nowrap',
  border: 0,
} as const
