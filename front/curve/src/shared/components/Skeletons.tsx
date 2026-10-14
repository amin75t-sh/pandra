import { Box, Skeleton } from '@mui/material'
import { tokens } from '../../theme/tokens'

/**
 * Placeholders shaped like the screen that is loading, instead of a lone
 * spinner on a blank page: the layout is there at once and fills in, which
 * reads as faster on a slow connection. Purely decorative (`aria-hidden`);
 * each screen keeps its own `aria-busy`/status text where it has one.
 */

const block = { bgcolor: tokens.neutral3, borderRadius: '16px' } as const

/** One card-sized block. */
export function CardSkeleton({ height = 72 }: { height?: number }) {
  return <Skeleton variant="rounded" animation="wave" height={height} sx={block} />
}

/** A generic screen: a title line and a stack of cards. */
export function PageSkeleton({ cards = 4 }: { cards?: number }) {
  return (
    <Box aria-hidden sx={{ display: 'grid', gap: '12px', pt: '8px' }}>
      <Skeleton variant="rounded" animation="wave" width="45%" height={22} sx={{ ...block, borderRadius: '8px' }} />
      {Array.from({ length: cards }, (_, i) => <CardSkeleton key={i} height={i === 0 ? 96 : 72} />)}
    </Box>
  )
}

/** Home under its header: the two quick tiles, then the cards below them. */
export function HomeSkeleton() {
  return (
    <Box aria-hidden sx={{ display: 'grid', gap: '12px' }}>
      <Box sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
        <CardSkeleton height={170} />
        <CardSkeleton height={170} />
      </Box>
      <CardSkeleton height={64} />
      <CardSkeleton height={150} />
    </Box>
  )
}

/** Profile: cover band, avatar, name, the stat grid and the plan card. */
export function ProfileSkeleton() {
  return (
    <Box aria-hidden sx={{ display: 'grid', justifyItems: 'center', gap: '10px' }}>
      <Skeleton variant="rectangular" animation="wave" height={100} sx={{ ...block, borderRadius: 0, width: '100%' }} />
      <Skeleton variant="circular" animation="wave" width={80} height={80} sx={{ mt: '-50px', bgcolor: tokens.neutral3 }} />
      <Skeleton variant="rounded" animation="wave" width={140} height={20} sx={{ ...block, borderRadius: '8px' }} />
      <Box sx={{ width: '100%', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
        {Array.from({ length: 4 }, (_, i) => <CardSkeleton key={i} height={58} />)}
      </Box>
      <Box sx={{ width: '100%' }}><CardSkeleton height={150} /></Box>
    </Box>
  )
}
