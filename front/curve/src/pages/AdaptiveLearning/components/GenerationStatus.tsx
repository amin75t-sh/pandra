import { Box, CircularProgress, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { SecondaryButton } from '../../../shared/components/Buttons'
import { jobStatusMessage } from '../../../shared/api/adaptiveLearningMappers'
import type { GenerationJobResponse } from '../../../shared/types/adaptiveLearning'

interface Props {
  job: Pick<GenerationJobResponse, 'status' | 'error_code'> | null
  onRetry?: () => void
}

/** Maps a generation job's status to the approved Persian message while
 * content is being built — shown between session creation and a ready
 * roadmap preview / lesson. */
export function GenerationStatus({ job, onRetry }: Props) {
  const failed = job?.status === 'failed'
  return (
    <Box
      role="status"
      aria-live="polite"
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: '14px',
        textAlign: 'center',
        p: '36px 20px',
      }}
    >
      {!failed && <CircularProgress size={32} sx={{ color: tokens.accent }} />}
      <Typography sx={{ fontSize: 13, fontWeight: 700, color: failed ? tokens.error : tokens.fg }}>
        {job ? jobStatusMessage(job) : 'در حال آماده‌سازی…'}
      </Typography>
      {failed && onRetry && (
        <SecondaryButton onClick={onRetry} sx={{ maxWidth: 180 }}>
          تلاش دوباره
        </SecondaryButton>
      )}
    </Box>
  )
}
