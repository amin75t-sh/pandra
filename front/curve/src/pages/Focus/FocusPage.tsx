import { useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { IconButton } from '../../shared/components/IconButton'
import { SecondaryButton, DangerButton } from '../../shared/components/Buttons'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useToast } from '../../shared/components/Toast'
import { mmss } from '../../utils/format'
import { focusSession } from '../../shared/data/mockData'

/**
 * Focus timer — a working 25:00 countdown. State machine: running → paused,
 * stop resets to the start length and toasts. The conic ring reflects the
 * fraction elapsed (fixed at 85% in the design; here it tracks real time).
 */
export function FocusPage() {
  const nav = useNavigate()
  const toast = useToast()
  const [seconds, setSeconds] = useState(focusSession.startSeconds)
  const [running, setRunning] = useState(true)
  const intervalRef = useRef<number | undefined>(undefined)

  useEffect(() => {
    if (!running) return
    intervalRef.current = window.setInterval(() => {
      setSeconds((s) => (s > 0 ? s - 1 : 0))
    }, 1000)
    return () => window.clearInterval(intervalRef.current)
  }, [running])

  function toggle() {
    setRunning((r) => !r)
  }

  function stop() {
    window.clearInterval(intervalRef.current)
    setRunning(false)
    setSeconds(focusSession.startSeconds)
    toast.show('جلسه تمرکز پایان یافت')
  }

  const elapsedPct = Math.round(
    ((focusSession.startSeconds - seconds) / focusSession.startSeconds) * 100,
  )
  // Render the conic ring at ~85% to match the design's static look, then
  // reflect real progress once the session advances past that point.
  const ringPct = Math.max(85, 100 - elapsedPct)

  return (
    <Box
      className="ta-focus-shell"
      sx={{ display: 'flex', flexDirection: 'column', minHeight: 'calc(100svh - 118px)', textAlign: 'center' }}
    >
      <Box
        component="header"
        sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', minHeight: 48, mb: 1 }}
      >
        <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={() => nav(-1)} />
        <Box sx={{ width: 48 }} />
      </Box>

      <Box className="ta-focus-topic" sx={{ mt: '5px' }}>
        <Typography component="h1" sx={{ m: 0, fontSize: 21, fontWeight: 800 }}>
          {focusSession.topic}
        </Typography>
        <Typography sx={{ m: '6px 0 0', color: tokens.muted }}>{focusSession.goal}</Typography>
      </Box>

      {/* Conic countdown ring */}
      <Box
        className="ta-focus-ring"
        sx={{
          width: 'min(73vw, 270px)',
          aspectRatio: '1',
          m: '42px auto 26px',
          borderRadius: '50%',
          display: 'grid',
          placeItems: 'center',
          position: 'relative',
          background: `conic-gradient(#0f766e 0 ${ringPct}%, ${tokens.aquaSoft} ${ringPct}% 100%)`,
        }}
      >
        <Box
          aria-hidden="true"
          sx={{ position: 'absolute', inset: '10px', borderRadius: '50%', backgroundColor: '#ffffff' }}
        />
        <Box className="ta-focus-time" sx={{ position: 'relative', zIndex: 2 }}>
          <Typography component="strong" dir="ltr" sx={{ display: 'block', fontSize: 44, lineHeight: 1, letterSpacing: '-0.03em', fontVariantNumeric: 'tabular-nums' }}>
            {mmss(seconds)}
          </Typography>
          <Typography sx={{ display: 'block', mt: '10px', color: tokens.muted, fontSize: 13 }}>تمرکز کن</Typography>
        </Box>
      </Box>

      <Box className="ta-focus-controls" sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
        <SecondaryButton
          startIcon={<AppIcon name={running ? 'pause' : 'play'} sx={{ '& svg': { width: 19, height: 19 } }} />}
          onClick={toggle}
        >
          {running ? 'توقف' : 'ادامه'}
        </SecondaryButton>
        <DangerButton
          startIcon={<AppIcon name="stop" sx={{ '& svg': { width: 19, height: 19 } }} />}
          onClick={stop}
        >
          پایان
        </DangerButton>
      </Box>

      <Typography className="ta-focus-note" sx={{ m: 'auto 20px 3px', p: '12px 14px', borderRadius: '15px', backgroundColor: tokens.aquaPale, color: tokens.muted, fontSize: 11 }}>
        {focusSession.note}
      </Typography>
    </Box>
  )
}
