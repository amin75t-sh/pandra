import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import pandaQuiz from '../../../assets/mascot/panda-quiz.webp'
import pandaReading from '../../../assets/mascot/panda-reading.webp'

interface Tile {
  image: string
  title: string
  sub: string
  cta: string
  href: string
}

/**
 * Home quick-actions grid — two image-card tiles (continue studying / take
 * the stage quiz). The third "ask the tutor" tile was dropped: HomeHeader's
 * persistent پاندرابات pill now covers that entry point, so this avoids a
 * duplicate CTA to the same destination.
 */
export function QuickTileGrid({ continueTo, quizTo }: { continueTo: string | null; quizTo: string | null }) {
  const nav = useNavigate()
  const tiles: Tile[] = [
    { image: pandaReading, title: 'ادامهٔ مطالعه', sub: 'ادامهٔ نقشهٔ راه فعال', cta: 'ادامه', href: continueTo ?? '/app/roadmap' },
    { image: pandaQuiz, title: 'آزمون این مرحله', sub: 'خودت رو بسنج!', cta: 'شروع', href: quizTo ?? '/app/roadmap' },
  ]

  return (
    <Box className="ta-tile-grid" sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '10px', mb: '20px' }}>
      {tiles.map((t, index) => (
        <Box
          key={t.title}
          component="button"
          type="button"
          onClick={() => nav(t.href)}
          className="ta-tile"
          sx={{
            position: 'relative',
            height: 198,
            display: 'grid',
            gridTemplateRows: '46px minmax(0, 1fr) 28px',
            p: '12px 8px 8px',
            border: `1px solid ${tokens.border}`,
            borderRadius: '12px',
            overflow: 'hidden',
            cursor: 'pointer',
            textAlign: 'start',
            boxShadow: 'none',
            backgroundColor: index === 0 ? tokens.accentSoft : tokens.neutral3,
            '&:active': { opacity: 0.92 },
          }}
        >
          <Box sx={{ minWidth: 0, position: 'relative', zIndex: 2, textAlign: 'center' }}>
            <Typography component="strong" sx={{ display: 'block', fontSize: 14, lineHeight: 1.5, fontWeight: 850, color: tokens.primary1, whiteSpace: 'nowrap' }}>
              {t.title}
            </Typography>
            <Typography component="small" sx={{ display: 'block', color: tokens.muted, fontSize: 10, lineHeight: 1.5 }}>
              {t.sub}
            </Typography>
          </Box>
          <Box component="img" src={t.image} alt="" sx={{ alignSelf: 'end', justifySelf: 'center', width: '100%', height: 116, objectFit: 'contain', pointerEvents: 'none' }} />
          <Box sx={{ zIndex: 3, justifySelf: 'start', alignSelf: 'end', display: 'inline-flex', alignItems: 'center', gap: '2px', borderRadius: '99px', backgroundColor: tokens.primary2, color: tokens.accentOn, fontSize: 10.5, lineHeight: 1, fontWeight: 750, px: '10px', height: 24 }}>
            {t.cta}
            <AppIcon name="chevron" sx={{ '& svg': { width: 13, height: 13 } }} />
          </Box>
        </Box>
      ))}
    </Box>
  )
}
