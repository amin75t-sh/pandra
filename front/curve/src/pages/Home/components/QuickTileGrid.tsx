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
  /** CTA pill fill — a darker/different shade than `fill` per Figma, not a
   *  reuse of it (the two tiles don't even share the same relationship). */
  ctaFill: string
  /** Physical side (not logical start/end) the CTA hugs, per Figma: it's a
   *  fixed visual position, not one that should flip with writing direction.
   *  Note: this is the value *authored*, run through the app's RTL cache
   *  (stylis-plugin-rtl), which mirrors `left`/`right` — so it ends up on
   *  the opposite physical side from what's written here. */
  ctaSide: 'left' | 'right'
  /** Quiz mascot is mirrored in Figma (`matrix(-1,0,0,1,0,0)`) so it faces
   *  its own CTA, which sits on the opposite side from the reading mascot's. */
  flip?: boolean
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
    {
      image: pandaReading, title: 'ادامهٔ مطالعه', sub: 'ادامهٔ نقشهٔ راه فعال', cta: 'ادامه',
      href: continueTo ?? '/app/roadmap',
      fill: 'rgba(114, 161, 148, 0.4)', ctaFill: 'rgba(114, 161, 148, 0.4)', ctaSide: 'left',
    },
    {
      image: pandaQuiz, title: 'آزمون این مرحله', sub: 'خودت رو بسنج!', cta: 'شروع',
      href: quizTo ?? '/app/roadmap',
      fill: 'rgba(31, 84, 135, 0.3)', ctaFill: 'rgba(15, 66, 116, 0.3)', ctaSide: 'right', flip: true,
    },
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
            width: '100%',
            height: 200,
            display: 'grid',
            gridTemplateRows: '46px 133px 28px',
            p: '12px 10px',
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
            <Typography component="strong" sx={{ mb: '5px', display: 'block', fontSize: 14, lineHeight: '22px', fontWeight: 700, color: tokens.fg, whiteSpace: 'nowrap' }}>
              {t.title}
            </Typography>
            <Typography component="small" sx={{ display: 'block', color: tokens.muted, fontSize: 11, lineHeight: '15px' }}>
              {t.sub}
            </Typography>
          </Box>
          {/* Fixed 142×133 frame per Figma. The mascots are square, so
              `contain` paints them 133×133 centred — the width is the
              frame, not the art. `maxWidth` keeps narrow phones scaling
              down instead of clipping. */}
          <Box
            component="img"
            src={t.image}
            alt=""
            sx={{
              alignSelf: 'start', justifySelf: 'center',
              width: 140, maxWidth: '100%', height: 140, objectFit: 'contain',
              transform: t.flip ? 'scaleX(-1)' : undefined,
              pointerEvents: 'none',
            }}
          />
          <Box sx={{ position: 'relative' }}>
            <Box
              sx={{
                position: 'absolute', bottom:30, [t.ctaSide]: 0,
                zIndex: 3, display: 'inline-flex', alignItems: 'center', gap: '4px',
                borderRadius: '9999px', backgroundColor: t.ctaFill, color: tokens.fg,
                fontSize: 12, lineHeight: '15px', fontWeight: 400, px: '8px', height: 28,
              }}
            >
              {t.cta}
              <AppIcon name="chevron" sx={{ '& svg': { width: 20, height: 20 } }} />
            </Box>
          </Box>
        </Box>
      ))}
    </Box>
  )
}
