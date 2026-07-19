import { useEffect, useState } from 'react'
import { Box, Link, Typography } from '@mui/material'
import { toFa } from '../../../utils/faDigits'

/** "ارسال دوباره" with a countdown; becomes a link when it hits zero. */
export function ResendTimer({ seconds = 28, onResend }: { seconds?: number; onResend: () => void }) {
  const [left, setLeft] = useState(seconds)

  useEffect(() => {
    if (left <= 0) return
    const t = setTimeout(() => setLeft((s) => s - 1), 1000)
    return () => clearTimeout(t)
  }, [left])

  const mm = String(Math.floor(left / 60)).padStart(2, '0')
  const ss = String(left % 60).padStart(2, '0')

  return (
    <Box sx={{ display: 'flex', justifyContent: 'center', gap: 0.75, mt: 2.5 }}>
      <Typography variant="caption" sx={{ color: 'text.secondary' }}>
        کد رو دریافت نکردی؟
      </Typography>
      {left > 0 ? (
        <Typography variant="caption" sx={{ color: 'primary.main', fontWeight: 600 }}>
          ارسال دوباره (<Box component="span" dir="ltr">{toFa(`${mm}:${ss}`)}</Box>)
        </Typography>
      ) : (
        <Link
          component="button"
          type="button"
          variant="caption"
          sx={{ fontWeight: 600 }}
          onClick={() => {
            onResend()
            setLeft(seconds)
          }}
        >
          ارسال دوباره کد
        </Link>
      )}
    </Box>
  )
}
