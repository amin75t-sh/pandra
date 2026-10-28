import type { ReactNode } from 'react'
import { Box, Drawer, Typography, type SxProps, type Theme } from '@mui/material'
import { tokens } from '../../../theme/tokens'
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

/** Outline icons drawn for these screens (stroke follows currentColor). */
export function Icon({ name, size = 20 }: { name: 'close' | 'back' | 'pause' | 'flag' | 'chevron' | 'clock' | 'paper' | 'check' | 'chat' | 'camera' | 'send' | 'lock'; size?: number }) {
  const common = { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const, 'aria-hidden': true }
  switch (name) {
    case 'close': return <svg {...common}><path d="M6 6l12 12M18 6 6 18" /></svg>
    case 'back': return <svg {...common}><path d="M9.5 6l6 6-6 6" /></svg>
    case 'pause': return <svg {...common} fill="currentColor" stroke="none"><rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>
    case 'flag': return <svg {...common}><path d="M5 21V4h11l-2 4 2 4H5" /></svg>
    case 'chevron': return <svg {...common}><path d="m6 9 6 6 6-6" /></svg>
    case 'clock': return <svg {...common} strokeWidth={1.9}><circle cx="12" cy="13" r="7.5" /><path d="M12 9.5V13l2.5 2" /></svg>
    case 'paper': return <svg {...common} strokeWidth={1.9}><path d="M5 4h10l4 4v12H5z" /><path d="M8 12h8M8 16h5" /></svg>
    case 'check': return <svg {...common} strokeWidth={2.6}><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>
    case 'chat': return <svg {...common} strokeWidth={1.9}><path d="M20 12a8 8 0 0 1-11.6 7.1L4 20l1-4.2A8 8 0 1 1 20 12z" /></svg>
    case 'camera': return <svg {...common} strokeWidth={1.8}><path d="M4 8h3l2-2.5h6L17 8h3v11H4z" /><circle cx="12" cy="13" r="3.5" /></svg>
    case 'send': return <svg {...common} style={{ transform: 'scaleX(-1)' }}><path d="M4 12h15M13 6l6 6-6 6" /></svg>
    case 'lock': return <svg {...common} strokeWidth={1.9}><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>
  }
}

/** The panda of the result screen. */
export function PandaFace({ size = 96 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" role="img" aria-label="پاندا" style={{ flexShrink: 0 }}>
      <circle cx="28" cy="30" r="17" fill="#1F2A26" /><circle cx="92" cy="30" r="17" fill="#1F2A26" />
      <ellipse cx="60" cy="66" rx="46" ry="42" fill="#FFFFFF" />
      <ellipse cx="41" cy="62" rx="12" ry="15" fill="#1F2A26" transform="rotate(-18 41 62)" />
      <ellipse cx="79" cy="62" rx="12" ry="15" fill="#1F2A26" transform="rotate(18 79 62)" />
      <path d="M37 60q6-6 12 0" fill="none" stroke="#FFFFFF" strokeWidth="3" strokeLinecap="round" />
      <path d="M71 60q6-6 12 0" fill="none" stroke="#FFFFFF" strokeWidth="3" strokeLinecap="round" />
      <ellipse cx="60" cy="78" rx="6" ry="4.5" fill="#1F2A26" />
      <path d="M50 85c5 7 15 7 20 0" fill="#1F2A26" stroke="#1F2A26" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="30" cy="80" r="6" fill="#F4B6A6" opacity="0.7" /><circle cx="90" cy="80" r="6" fill="#F4B6A6" opacity="0.7" />
    </svg>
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
