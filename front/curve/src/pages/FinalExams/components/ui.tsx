import type { ReactNode } from 'react'
import { Box, Drawer, Typography, type SxProps, type Theme } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { LineIcon } from '../../../shared/icons/LineIcon'
import type { UiGlyph } from '../../../shared/icons/lineGlyphs'
import pandaAvatar from '../../../assets/mascot/panda-avatar.webp'
import pandaQuiz from '../../../assets/mascot/panda-quiz.webp'
import { TONES, type Tone } from './tones'

/** Shared pieces of the final-exam screens: the bottom sheet, the two button
 * weights, status tags and the panda. Colours are theme roles, so the dark
 * scheme follows. */

export function Tag({ tone, children, sx }: { tone: Tone; children: ReactNode; sx?: SxProps<Theme> }) {
  const t = TONES[tone]
  return (
    <Box component="span" sx={[{
      flexShrink: 0, fontSize: 11, fontWeight: 700, borderRadius: '8px', px: '8px', py: '3px',
      whiteSpace: 'nowrap', bgcolor: t.bg, color: t.fg,
    }, ...(Array.isArray(sx) ? sx : [sx])]}>
      {children}
    </Box>
  )
}

const btnBase = {
  minHeight: 52, borderRadius: '16px', fontFamily: 'inherit', fontSize: 15, fontWeight: 700,
  cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '6px',
  px: '12px', textDecoration: 'none', '&:disabled': { opacity: 0.55, cursor: 'default' },
} as const

interface BtnProps {
  children: ReactNode
  onClick?: () => void
  disabled?: boolean
  sx?: SxProps<Theme>
  'aria-label'?: string
}

export function SolidButton({ children, onClick, disabled, sx, ...rest }: BtnProps) {
  return (
    <Box component="button" type="button" onClick={onClick} disabled={disabled} aria-label={rest['aria-label']}
      sx={[{ ...btnBase, border: 'none', bgcolor: tokens.accentStrong, color: tokens.accentOn }, ...(Array.isArray(sx) ? sx : [sx])]}>
      {children}
    </Box>
  )
}

export function OutlineButton({ children, onClick, disabled, sx, ...rest }: BtnProps) {
  return (
    <Box component="button" type="button" onClick={onClick} disabled={disabled} aria-label={rest['aria-label']}
      sx={[{ ...btnBase, border: `1px solid ${tokens.borderStrong}`, bgcolor: tokens.surface, color: tokens.fg }, ...(Array.isArray(sx) ? sx : [sx])]}>
      {children}
    </Box>
  )
}

export function TextButton({ children, onClick, disabled, sx }: BtnProps) {
  return (
    <Box component="button" type="button" onClick={onClick} disabled={disabled}
      sx={[{ ...btnBase, minHeight: 44, border: 'none', bgcolor: 'transparent', color: tokens.muted, fontSize: 13 }, ...(Array.isArray(sx) ? sx : [sx])]}>
      {children}
    </Box>
  )
}

/** A bottom sheet with the grab handle, sized to the app column. */
export function Sheet({ open, onClose, label, children }: { open: boolean; onClose: () => void; label: string; children: ReactNode }) {
  return (
    <Drawer anchor="bottom" open={open} onClose={onClose}
      slotProps={{ paper: { 'aria-label': label, sx: {
        maxWidth: 430, mx: 'auto', borderTopLeftRadius: '24px', borderTopRightRadius: '24px',
        p: '10px 18px calc(20px + env(safe-area-inset-bottom))', bgcolor: tokens.surface,
        display: 'flex', flexDirection: 'column', gap: '14px',
      } } }}>
      <Box aria-hidden="true" sx={{ alignSelf: 'center', width: 40, height: 4, borderRadius: '2px', bgcolor: tokens.borderStrong }} />
      {children}
    </Drawer>
  )
}

export function SheetHead({ title, sub }: { title: string; sub?: string }) {
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
      <Typography component="h2" sx={{ m: 0, fontSize: 18, fontWeight: 800, color: tokens.fg }}>{title}</Typography>
      {sub && <Typography sx={{ fontSize: 13, color: tokens.muted, lineHeight: 1.7 }}>{sub}</Typography>}
    </Box>
  )
}

export function Note({ tone = 'warning', children }: { tone?: 'warning' | 'info'; children: ReactNode }) {
  return (
    <Box sx={{
      borderRadius: '14px', p: '10px 12px', fontSize: 13, lineHeight: 1.8,
      bgcolor: tone === 'warning' ? tokens.warningSoft : tokens.accentPale,
      color: tone === 'warning' ? tokens.warningText : tokens.accentStrong,
    }}>
      {children}
    </Box>
  )
}

/** A rounded square holding a glyph — the leading mark of a row or card. */
export function IconTile({ tone = 'pale', size = 40, children }: { tone?: Tone; size?: number; children: ReactNode }) {
  const t = TONES[tone]
  return (
    <Box component="span" aria-hidden="true" sx={{
      width: size, height: size, borderRadius: `${Math.round(size * 0.32)}px`, flexShrink: 0,
      display: 'flex', alignItems: 'center', justifyContent: 'center', bgcolor: t.bg, color: t.fg,
    }}>
      {children}
    </Box>
  )
}

/** The app's line glyphs under the names these screens use. */
const ICON_GLYPH = {
  close: 'close', back: 'back', pause: 'pause', play: 'play', restart: 'restart', flag: 'flag', chevron: 'chevron',
  clock: 'timer', paper: 'paper', check: 'check', chat: 'chat', camera: 'camera', send: 'send', lock: 'lock',
  exam: 'exam', list: 'list', gift: 'gift', layers: 'layers', compass: 'compass', bulb: 'bulb', target: 'target',
  trophy: 'trophy', report: 'report', book: 'book',
} as const satisfies Record<string, UiGlyph>

export type IconName = keyof typeof ICON_GLYPH

export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return <LineIcon name={ICON_GLYPH[name]} size={size} />
}

/** The app's panda mascot: `hero` writes an exam (result screen), `face` is the round avatar. */
export function Panda({ kind = 'face', size = 40 }: { kind?: 'hero' | 'face'; size?: number }) {
  return (
    <Box component="img" src={kind === 'hero' ? pandaQuiz : pandaAvatar} alt="پاندا" width={size} height={size}
      sx={{ width: size, height: size, objectFit: 'contain', flexShrink: 0, display: 'block' }} />
  )
}

/** Header bar of the full-screen exam pages (white, under the status bar). */
export function ScreenBar({ children }: { children: ReactNode }) {
  return (
    <Box component="header" sx={{
      position: 'sticky', top: 0, zIndex: 10, bgcolor: tokens.surface, borderBottom: `1px solid ${tokens.border}`,
      display: 'flex', flexDirection: 'column',
    }}>
      {children}
    </Box>
  )
}

/** A sticky bar at the bottom of a full-screen page. */
export function FootBar({ children }: { children: ReactNode }) {
  return (
    <Box component="footer" sx={{
      position: 'sticky', bottom: 0, zIndex: 10, mt: 'auto', bgcolor: tokens.surface, borderTop: `1px solid ${tokens.border}`,
      p: '10px 16px calc(14px + env(safe-area-inset-bottom))',
    }}>
      {children}
    </Box>
  )
}
