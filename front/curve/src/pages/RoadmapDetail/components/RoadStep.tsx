import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import type { IconName } from '../../../shared/icons/AppIcon'
import { ProgressTrack } from '../../../shared/components/ProgressTrack'
import { Chip } from '../../../shared/components/Chip'
import { xp } from '../../../utils/format'
import { toFa } from '../../../utils/faDigits'
import type { RoadStep as RoadStepData } from '../../../shared/types/roadmap'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { BambooPrice } from '../../../shared/components/BambooChip'

export interface RoadStepProps {
  step: RoadStepData
  index: number
  /** Bamboo that opening this step's lesson will cost — only for a lesson
   *  not generated yet (an opened one reopens free). `null`: show nothing. */
  price?: number | null
}

/** Only the current and finished steps carry a badge; a locked step's
 * padlock marker already says it. */
const STATE_LABEL: Record<RoadStepData['state'], string | null> = {
  done: 'کامل شد',
  active: 'مرحلهٔ فعلی',
  open: null,
  locked: null,
}

/** A single roadmap journey step — marker, card, progress, chips. */
export function RoadStep({ step, index, price }: RoadStepProps) {
  const marker: IconName | number =
    step.state === 'done' ? 'check' : step.state === 'locked' ? 'lock' : step.n
  const locked = step.state === 'locked'

  return (
    <Box
      className="ta-road-step"
      sx={{
        position: 'relative',
        mb: '14px',
        animation: 'ta-enter .5s ease both',
        animationDelay: `${index * 0.07}s`,
      }}
    >
      {/* Marker */}
      <Box
        className="ta-step-marker"
        sx={{
          position: 'absolute',
          zIndex: 2,
          insetInlineStart: '-34px',
          top: '16px',
          width: 28,
          height: 28,
          borderRadius: '50%',
          display: 'grid',
          placeItems: 'center',
          fontSize: 12,
          fontWeight: 800,
          color: step.state === 'done' ? tokens.accentOn : step.state === 'active' ? tokens.accentOn : tokens.muted,
          backgroundColor: step.state === 'done' ? tokens.success1 : step.state === 'active' ? tokens.teal : tokens.surface,
          border: '2px solid',
          borderColor: step.state === 'done' ? tokens.success1 : step.state === 'active' ? tokens.teal : tokens.border,
        }}
      >
        {typeof marker === 'number' ? (
          toFa(marker)
        ) : (
          <AppIcon name={marker} sx={{ '& svg': { width: 14, height: 14 } }} />
        )}
      </Box>

      {/* Card */}
      <Box
        sx={{
          position: 'relative',
          p: '14px 15px',
          display: 'grid',
          gap: '10px',
          borderRadius: '18px',
          border: '1px solid',
          borderColor: step.state === 'active' ? tokens.primaryLow : tokens.border,
          backgroundColor: locked ? tokens.surfaceSunk : tokens.surface,
          boxShadow: 'none',
        }}
      >
        {step.today && (
          <Box
            className="ta-today-flag"
            sx={{
              position: 'absolute',
              top: '-9px',
              insetInlineEnd: '14px',
              fontSize: 11,
              fontWeight: 800,
              color: tokens.accentOn,
              backgroundColor: tokens.coral,
              px: '10px',
              py: '3px',
              borderRadius: '99px',
            }}
          >
            امروز
          </Box>
        )}

        <Box sx={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: '8px', alignItems: 'start' }}>
          <Box sx={{ minWidth: 0 }}>
            <Typography component="small" sx={{ color: tokens.muted, fontSize: 11 }}>
              مرحله {toFa(step.n)}
            </Typography>
            <MarkdownText component="h3" variant="inline" sx={{ m: '2px 0 1px', fontSize: 15, fontWeight: 700, opacity: locked ? 0.6 : 1 }}>
              {step.title}
            </MarkdownText>
            <MarkdownText variant="compact" color={tokens.muted} sx={{ m: 0, fontSize: 11 }}>
              {step.meta}
            </MarkdownText>
          </Box>
          {STATE_LABEL[step.state] && (
          <Box
            className={`ta-road-state ta-road-state--${step.state}`}
            sx={{
              alignSelf: 'start',
              fontSize: 11,
              fontWeight: 600,
              borderRadius: '99px',
              px: '10px',
              py: '4px',
              whiteSpace: 'nowrap',
              color:
                step.state === 'done'
                  ? tokens.success1
                  : step.state === 'active'
                    ? tokens.accent
                    : tokens.muted,
              backgroundColor:
                step.state === 'done'
                  ? tokens.successSoft
                  : step.state === 'active'
                    ? tokens.aquaSoft
                    : tokens.aquaPale,
            }}
          >
            {STATE_LABEL[step.state]}
          </Box>
          )}
        </Box>

        {step.progress ? (
          <Box sx={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: '8px', alignItems: 'center' }}>
            <ProgressTrack value={step.progress} />
            <Typography sx={{ fontSize: 11, fontWeight: 700, color: tokens.accent }}>{toFa(step.progress)}٪</Typography>
          </Box>
        ) : null}

        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
          {step.time && (
            <Chip icon="focus">{step.time}</Chip>
          )}
          {step.xp ? <Chip variant="xp" icon="bolt">{xp(step.xp)}</Chip> : null}
          {step.reward && <Chip variant="reward" icon="medal">نشان طلایی</Chip>}
          {price != null && <BambooPrice amount={price} label="درس" />}
        </Box>
      </Box>
    </Box>
  )
}
