import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import type { LearningNodeState } from '../../../shared/types/adaptiveLearning'
import { MarkdownText } from '../../../shared/components/MarkdownText'

export type { LearningNodeState }

const STATE_META: Record<LearningNodeState, { color: string; soft: string; icon: string }> = {
  locked: { color: tokens.learningLocked, soft: tokens.learningLockedSoft, icon: '🔒' },
  active: { color: tokens.learningActive, soft: tokens.learningActiveSoft, icon: '▶' },
  complete: { color: tokens.learningComplete, soft: tokens.learningCompleteSoft, icon: '✓' },
  review: { color: tokens.learningReview, soft: tokens.learningReviewSoft, icon: '↻' },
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
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: '8px',
        p: compact ? '8px 10px' : '10px 12px',
        borderRadius: compact ? '12px' : '14px',
        backgroundColor: meta.soft,
        border: `1px solid ${meta.color}`,
      }}
    >
      <Box
        aria-hidden="true"
        sx={{
          width: compact ? 20 : 24,
          height: compact ? 20 : 24,
          flex: 'none',
          borderRadius: '50%',
          backgroundColor: meta.color,
          color: tokens.accentOn,
          display: 'grid',
          placeItems: 'center',
          fontSize: compact ? 10 : 12,
        }}
      >
        {meta.icon}
      </Box>
      <MarkdownText
        component="span"
        variant="inline"
        sx={{
          fontSize: compact ? 11 : 12,
          fontWeight: 700,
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
          sx={{
            flex: 'none',
            fontSize: 11,
            fontWeight: 700,
            px: '7px',
            py: '2px',
            borderRadius: '99px',
            backgroundColor: tokens.learningReviewSoft,
            color: tokens.error1,
          }}
        >
          جبرانی
        </Box>
      )}
    </Box>
  )
}
