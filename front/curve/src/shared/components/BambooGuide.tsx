import { useId, useState } from 'react'
import { Box, Dialog } from '@mui/material'
import { tokens } from '../../theme/tokens'
import type { FeatureState } from '../api/billingApi'
import {
  ROADMAP_GENERATE_FEATURE_KEY,
  TUTOR_IMAGE_FEATURE_KEY,
  TUTOR_MESSAGE_FEATURE_KEY,
  bambooPrices,
} from '../api/billingMappers'
import { PrimaryButton } from './Buttons'
import panda from '../../assets/plans/panda.webp'

const actions: Record<string, string> = {
  [TUTOR_MESSAGE_FEATURE_KEY]: 'هر پیام چت',
  [TUTOR_IMAGE_FEATURE_KEY]: 'هر بار آپلود عکس',
  [ROADMAP_GENERATE_FEATURE_KEY]: 'هر بار ساخت درسنامه',
  'final_exam.open': 'هر بار شرکت در امتحان نهایی',
}

export function BambooGuide({ features }: { features?: Record<string, FeatureState> }) {
  const [open, setOpen] = useState(false)
  const titleId = useId()
  const prices = bambooPrices(features ?? {})
  const close = () => setOpen(false)

  return (
    <>
      <Box component="button" type="button" onClick={() => setOpen(true)} aria-haspopup="dialog" sx={{
        display: 'flex', alignItems: 'center', gap: '5px', minHeight: 40, my: '-5px', p: 0,
        cursor: 'pointer', border: 0, bgcolor: 'transparent', color: tokens.accent,
        fontSize: 13, fontWeight: 600, whiteSpace: 'nowrap',
      }}>
        <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
          <rect x="2" y="2" width="16" height="16" rx="4" />
          <path d="M8 8a2 2 0 1 1 3.2 1.6Q10 10.4 10 11M10 14h.01" />
        </svg>
        بامبو چیه؟
      </Box>
      <Dialog
        open={open}
        onClose={close}
        aria-labelledby={titleId}
        slotProps={{
          backdrop: { sx: { bgcolor: tokens.neutralLow } },
          paper: { sx: {
            width: 300, maxWidth: 'calc(100% - 32px)', m: '16px', p: '8px',
            borderRadius: '16px', border: `1px solid ${tokens.surfaceSunk}`, bgcolor: tokens.bg, boxShadow: 'none',
          } },
        }}
      >
        <Box component="img" src={panda} alt="" sx={{ width: 120, height: 128, mx: 'auto', flexShrink: 0 }} />
        <Box sx={{ my: '16px', fontSize: 13, lineHeight: '20px', color: tokens.muted }}>
          <Box component="h2" id={titleId} sx={{ m: 0, fontSize: 'inherit', color: tokens.fg }}>بامبو چیه؟</Box>
          بامبو اعتبار استفاده از امکانات هوشمند پاندراست. هر بار که از قابلیت‌های هوش مصنوعی استفاده می‌کنی، تعدادی بامبو از موجودی‌ات کم می‌شه.
          {prices.length > 0 && (
            <Box component="ul" sx={{ m: 0, paddingInlineStart: '20px', color: tokens.fg }}>
              {prices.map(({ key, label, price }) => (
                <li key={key}><b>{actions[key] ?? label}:</b> {price} بامبو</li>
              ))}
            </Box>
          )}
          با خرید بامبو، اعتبارت رو افزایش بده و بیشتر از امکانات هوشمند پاندرا استفاده کن!
        </Box>
        <PrimaryButton onClick={close} sx={{ minHeight: 40, borderRadius: '20px', fontSize: 14, fontWeight: 400 }}>فهمیدم</PrimaryButton>
      </Dialog>
    </>
  )
}
