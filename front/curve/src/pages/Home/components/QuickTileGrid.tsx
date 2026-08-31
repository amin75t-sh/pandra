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
  /** Figma tile fill. Deliberately a literal rgba rather than a scheme token:
   *  the alpha is what carries it across light and dark, so it must not flip. */
  fill: string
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
    { image: pandaReading, title: 'ادامهٔ مطالعه', sub: 'ادامهٔ نقشهٔ راه فعال', cta: 'ادامه', href: continueTo ?? '/app/roadmap', fill: 'rgba(62, 131, 124, 0.4)' },
    { image: pandaQuiz, title: 'آزمون این مرحله', sub: 'خودت رو بسنج!', cta: 'شروع', href: quizTo ?? '/app/roadmap', fill: 'rgba(15, 66, 116, 0.4)' },
  ]

  return (
    <Box className="ta-tile-grid" sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '10px', mb: '20px' }}>
      {tiles.map((t) => (
        <Box
          key={t.title}
          component="button"
          type="button"
          onClick={() => nav(t.href)}
          className="ta-tile"
          sx={{
            position: 'relative',
            // 46 (title) + 133 (image) + 28 (cta) + 12/8 padding = 227.
            height: 227,
            display: 'grid',
            gridTemplateRows: '46px 133px 28px',
            p: '12px 8px 8px',
            border: `1px solid ${tokens.border}`,
            borderRadius: '12px',
            overflow: 'hidden',
            cursor: 'pointer',
            textAlign: 'start',
            boxShadow: 'none',
            backgroundColor: t.fill,
            '&:active': { opacity: 0.92 },
          }}
        >
          <Box sx={{ minWidth: 0, position: 'relative', zIndex: 2, textAlign: 'center' }}>
            <Typography component="strong" sx={{marginBottom:"5px", display: 'block', fontSize: 14, lineHeight: 1.5, fontWeight: 850, color: tokens.primary2, whiteSpace: 'nowrap' }}>
              {t.title}
            </Typography>
          
            <Typography component="small" sx={{ display: 'block', color: tokens.muted, fontSize: 10, lineHeight: 1.5 }}>
              {t.sub}
            </Typography>
          </Box>
          {/* Fixed 142×133 box per Figma. The mascots are square, so `contain`
              paints them 133×133 centred — the width is the frame, not the art.
              `maxWidth` keeps narrow phones scaling down instead of clipping. */}
          <Box component="img" src={t.image} alt="" sx={{ alignSelf: 'end', justifySelf: 'center', width: 142, maxWidth: '100%', height: 133, objectFit: 'contain', pointerEvents: 'none' }} />
          <Box sx={{ zIndex: 3, justifySelf: 'start', alignSelf: 'end', display: 'inline-flex', alignItems: 'center', gap: '2px', borderRadius: '99px', backgroundColor: tokens.primary2, color: tokens.accentOn, fontSize: 10.5, lineHeight: 1, fontWeight: 750, px: '10px', height: 24 }}>
            {t.cta}
            <AppIcon name="chevron" sx={{ '& svg': { width: 13, height: 13 } }} />
          </Box>
        </Box>
      ))}
    </Box>
  )
}
