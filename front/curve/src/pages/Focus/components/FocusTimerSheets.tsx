import { useEffect, type ReactNode } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { toFa } from '../../../utils/faDigits'
import pandaCoin from '../../../assets/panda-coin.png'
import pandaFocusStop from '../../../assets/mascot/panda-focus-stop.webp'

const FOCUS_CHOICES = [
  { minutes: 15, points: 5 },
  { minutes: 25, points: 12 },
  { minutes: 45, points: 30 },
  { minutes: 90, points: 70 },
] as const

interface SheetFrameProps {
  open: boolean
  titleId: string
  onClose: () => void
  children: ReactNode
  minHeight?: number
}

function SheetFrame({ open, titleId, onClose, children, minHeight }: SheetFrameProps) {
  useEffect(() => {
    if (!open) return

    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }

    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [open, onClose])

  if (!open) return null

  return (
    <Box
      role="presentation"
      onClick={onClose}
      sx={{
        position: 'fixed',
        inset: 0,
        zIndex: 50,
        display: 'flex',
        alignItems: 'flex-end',
        justifyContent: 'center',
        bgcolor: tokens.neutralLow,
      }}
    >
      <Box
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
        sx={{
          width: 'min(100%, 360px)',
          minHeight,
          maxHeight: 'min(90dvh, 560px)',
          overflowY: 'auto',
          bgcolor: tokens.neutral3,
          borderStartStartRadius: '24px',
          borderStartEndRadius: '24px',
          px: '16px',
          pt: '12px',
          pb: '24px',
          boxSizing: 'border-box',
          textAlign: 'center',
        }}
      >
        <Box
          aria-hidden="true"
          sx={{
            width: 102,
            height: 3,
            borderRadius: 99,
            bgcolor: '#1A3F61',
            mx: 'auto',
            mb: '20px',
          }}
        />
        {children}
      </Box>
    </Box>
  )
}

interface FocusStartSheetProps {
  open: boolean
  busy: boolean
  onClose: () => void
  onChooseMinutes: (minutes: number) => void
}

export function FocusStartSheet({ open, busy, onClose, onChooseMinutes }: FocusStartSheetProps) {
  return (
    <SheetFrame open={open} titleId="start-focus-title" onClose={onClose} minHeight={436}>
      <Typography id="start-focus-title" sx={{ color: '#4F596B', fontSize: 18, lineHeight: 1.6, mb: '14px' }}>
        شروع تایمر
      </Typography>
      <Typography sx={{ color: tokens.neutral7, fontSize: 17, lineHeight: 1.8, mb: '16px' }}>
        شروع کن، تمرکز کن، امتیاز بگیر!
      </Typography>

      <Box sx={{ display: 'grid', gap: '12px' }}>
        {FOCUS_CHOICES.map(({ minutes, points }, index) => (
          <Box
            key={minutes}
            component="button"
            type="button"
            autoFocus={index === 0}
            disabled={busy}
            onClick={() => onChooseMinutes(minutes)}
            aria-label={`${toFa(minutes)} دقیقه، ${toFa(points)} امتیاز`}
            sx={{
              width: '100%',
              minHeight: 48,
              px: '14px',
              border: 0,
              borderRadius: '28px',
              bgcolor: tokens.surface,
              color: tokens.fg,
              fontFamily: 'inherit',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              cursor: busy ? 'wait' : 'pointer',
              transition: 'transform 160ms ease, background-color 160ms ease',
              '&:hover': { bgcolor: tokens.surfaceRaised },
              '&:active': { transform: 'scale(0.985)' },
              '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2 },
              '&:disabled': { opacity: 0.66 },
              '@media (prefers-reduced-motion: reduce)': { transition: 'none' },
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <Box sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: tokens.primary3 }} />
              <Typography component="span" sx={{ fontSize: 15, fontWeight: 500 }}>
                {toFa(minutes)} دقیقه
              </Typography>
            </Box>

            <Box sx={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <Box
                sx={{
                  minWidth: 58,
                  height: 40,
                  px: '10px',
                  borderRadius: '24px',
                  bgcolor: tokens.primary3,
                  color: tokens.accentOn,
                  display: 'flex',
                  direction: 'ltr',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: '7px',
                  boxSizing: 'border-box',
                }}
              >
                <Box component="img" src={pandaCoin} alt="" sx={{ width: 24, height: 24 }} />
                <Typography component="span" dir="ltr" sx={{ fontSize: 14, lineHeight: 1, fontWeight: 500 }}>
                  {toFa(points)}
                </Typography>
              </Box>
              <AppIcon name="chevron" sx={{ width: 20, height: 20, color: tokens.primary2 }} />
            </Box>
          </Box>
        ))}
      </Box>

      {busy && <CircularProgress aria-label="در حال شروع تایمر" size={22} sx={{ mt: '16px', color: tokens.primary2 }} />}
    </SheetFrame>
  )
}

interface FocusStopSheetProps {
  open: boolean
  busy: boolean
  onConfirm: () => void
  onContinue: () => void
}

export function FocusStopSheet({ open, busy, onConfirm, onContinue }: FocusStopSheetProps) {
  return (
    <SheetFrame open={open} titleId="stop-focus-title" onClose={onContinue} minHeight={337}>
      <Typography id="stop-focus-title" sx={{ color: '#4F596B', fontSize: 18, lineHeight: 1.6, mb: '8px' }}>
        توقف تایمر
      </Typography>

      <Box sx={{ minHeight: 142, position: 'relative', textAlign: 'start' }}>
        <Typography sx={{ color: tokens.fg, fontSize: 14, fontWeight: 700, lineHeight: 1.8, whiteSpace: 'nowrap' }}>
          هنوز زمان مطالعه تموم نشده.
        </Typography>
        <Box
          component="img"
          src={pandaFocusStop}
          alt="پاندای ناراحت"
          sx={{ position: 'absolute', insetInlineStart: 0, top: 20, width: 118, height: 122, objectFit: 'contain' }}
        />
        <Typography sx={{ width: '66%', marginInlineStart: 'auto', pt: '16px', color: tokens.neutral7, fontSize: 13, lineHeight: 1.85 }}>
          توقف تایمر یعنی از دست دادن امتیاز
          <br />
          این مرحله.
          <br />
          می‌خوای بی‌خیالش و تو درس خوندن
          <br />
          تنهام بذاری؟ :(
        </Typography>
      </Box>

      <Box sx={{ display: 'grid', gap: '16px', mt: '10px' }}>
        <Box
          component="button"
          type="button"
          onClick={onConfirm}
          disabled={busy}
          sx={{
            minHeight: 36,
            border: 0,
            borderRadius: '22px',
            bgcolor: tokens.error,
            color: '#FFFFFF',
            fontFamily: 'inherit',
            fontSize: 15,
            fontWeight: 700,
            cursor: busy ? 'wait' : 'pointer',
            '&:hover': { bgcolor: tokens.error },
            '&:focus-visible': { outline: `2px solid ${tokens.errorLight}`, outlineOffset: 2 },
            '&:disabled': { opacity: 0.66 },
          }}
        >
          {busy ? <CircularProgress size={18} color="inherit" /> : 'توقف'}
        </Box>
        <Box
          component="button"
          type="button"
          onClick={onContinue}
          disabled={busy}
          sx={{
            minHeight: 36,
            border: `1px solid ${tokens.primary2}`,
            borderRadius: '22px',
            bgcolor: 'transparent',
            color: tokens.primary2,
            fontFamily: 'inherit',
            fontSize: 15,
            fontWeight: 500,
            cursor: 'pointer',
            '&:hover': { bgcolor: tokens.accentPale },
            '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: 2 },
            '&:disabled': { opacity: 0.66 },
          }}
        >
          ادامه تمرکز
        </Box>
      </Box>
    </SheetFrame>
  )
}
