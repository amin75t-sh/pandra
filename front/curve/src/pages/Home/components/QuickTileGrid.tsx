import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../../theme/tokens'
import { cn } from '../../../utils/cn'
import { AppIcon } from '../../../shared/icons/AppIcon'
import type { IconName } from '../../../shared/icons/AppIcon'

interface Tile {
  icon: IconName
  title: string
  sub: string
  href: string
  accent?: boolean
  wide?: boolean
}

/**
 * Home quick-actions grid — two equal tiles (continue / quiz) plus a wide
 * "ask AI" tile spanning both columns. Matches `.tile-grid` / `.tile`.
 */
export function QuickTileGrid({ continueTo, quizTo }: { continueTo: string | null; quizTo: string | null }) {
  const nav = useNavigate()
  const tiles: Tile[] = [
    { icon: 'focus', title: 'ادامهٔ مطالعه', sub: 'ادامهٔ نقشهٔ راه فعال', href: continueTo ?? '/app/roadmap', accent: true },
    { icon: 'target', title: 'آزمون این مرحله', sub: 'سنجش از روی کتاب', href: quizTo ?? '/app/roadmap' },
    { icon: 'chat', title: 'از همدرس بپرس', sub: 'سؤال درسی بپرس یا نقشهٔ راه بساز', href: '/app/tutor', wide: true },
  ]

  return (
    <Box className="ta-tile-grid" sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', mb: '18px' }}>
      {tiles.map((t) => (
        <Box
          key={t.title}
          component="button"
          type="button"
          onClick={() => nav(t.href)}
          className={cn('ta-tile', t.wide && 'ta-tile--wide', t.accent && 'ta-tile--accent')}
          sx={{
            gridColumn: t.wide ? '1 / -1' : undefined,
            minHeight: t.wide ? undefined : 92,
            p: '12px',
            border: '1px solid',
            borderColor: t.accent ? 'rgba(15, 118, 110, 0.30)' : tokens.border,
            borderRadius: '12px',
            backgroundColor: t.accent ? tokens.aquaPale : '#ffffff',
            display: 'flex',
            flexDirection: t.wide ? 'row' : 'column',
            justifyContent: t.wide ? 'center' : 'space-between',
            alignItems: t.wide ? 'center' : 'flex-start',
            gap: t.wide ? '10px' : 0,
            cursor: 'pointer',
            color: '#0b5f59',
            textAlign: 'start',
            boxShadow: 'none',
            transition: 'background .15s ease',
            '&:active': { backgroundColor: tokens.aquaPale },
          }}
        >
          <AppIcon name={t.icon} sx={{ '& svg': { width: 20, height: 20 } }} />
          <Box sx={{ flex: t.wide ? 1 : undefined }}>
            <Typography component="strong" sx={{ display: 'block', fontSize: 14, fontWeight: 700, color: tokens.fg }}>
              {t.title}
            </Typography>
            <Typography component="small" sx={{ display: 'block', color: tokens.muted, fontSize: 10, mt: '2px' }}>
              {t.sub}
            </Typography>
          </Box>
        </Box>
      ))}
    </Box>
  )
}
