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
    <Box className="ta-tile-grid" sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', mb: '18px' }}>
      {tiles.map((t) => (
        <Box
          key={t.title}
          component="button"
          type="button"
          onClick={() => nav(t.href)}
          className="ta-tile"
          sx={{
            position: 'relative',
            minHeight: 150,
            p: 0,
            border: 0,
            borderRadius: `${tokens.radius}px`,
            overflow: 'hidden',
            cursor: 'pointer',
            textAlign: 'start',
            boxShadow: 'none',
            backgroundColor: tokens.neutral8,
            '&:active': { opacity: 0.92 },
          }}
        >
          <Box
            component="img"
            src={t.image}
            alt=""
            sx={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' }}
          />
          <Box
            sx={{
              position: 'absolute',
              inset: 0,
              background: 'linear-gradient(180deg, rgba(20,58,52,0) 35%, rgba(20,58,52,0.85) 100%)',
            }}
          />
          <Box sx={{ position: 'relative', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', p: '10px' }}>
            <Typography component="strong" sx={{ display: 'block', fontSize: 13, fontWeight: 800, color: '#ffffff' }}>
              {t.title}
            </Typography>
            <Typography component="small" sx={{ display: 'block', color: 'rgba(255,255,255,0.82)', fontSize: 10, mt: '2px', mb: '8px' }}>
              {t.sub}
            </Typography>
            <Box
              sx={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '2px',
                alignSelf: 'flex-start',
                borderRadius: '99px',
                backgroundColor: 'rgba(255,255,255,0.94)',
                color: tokens.tealDark,
                fontSize: 11,
                fontWeight: 700,
                px: '10px',
                py: '5px',
              }}
            >
              {t.cta}
              <AppIcon name="chevron" sx={{ '& svg': { width: 13, height: 13 } }} />
            </Box>
          </Box>
        </Box>
      ))}
    </Box>
  )
}
