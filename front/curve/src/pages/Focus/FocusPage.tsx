import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useLocation } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppHeader } from '../../shared/components/AppHeader'
import { PrimaryButton, SecondaryButton, DangerButton } from '../../shared/components/Buttons'
import { useToast } from '../../shared/components/Toast'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useInAppHost, APP_BLOCKER_URL } from '../../shared/hooks/useInAppHost'
import { useUserProgress } from '../../shared/context/ProgressProvider'
import { errorMessage } from '../../shared/api/client'
import {
  startFocusSession, updateFocusSession, getFocusSummary,
} from '../../shared/api/accountApi'
import type { FocusSession, FocusStatus } from '../../shared/api/accountApi'
import { mmss } from '../../utils/format'
import { toFa } from '../../utils/faDigits'
import pandaTimerDesk from '../../assets/mascot/panda-timer-desk.webp'
import { FocusStartSheet, FocusStopSheet } from './components/FocusTimerSheets'

const DEFAULT_MINUTES = 25
/** How often a running session checkpoints its elapsed time to the backend. */
const CHECKPOINT_MS = 15_000

/**
 * Focus timer — a real, persisted session.
 *
 * The countdown is local (one tick per second), but every state change and a
 * periodic checkpoint are written to `/api/app/focus/sessions`, so a completed
 * session survives a reload and feeds the profile's focus-hours stat. Running
 * a session to zero awards XP exactly once, server-side.
 */
export function FocusPage() {
  const loc = useLocation()
  const toast = useToast()
  const { applyAward } = useUserProgress()
  useDocumentTitle('تمرکز')
  // App Blocker is a native screen, so it only exists inside the Android app.
  const inApp = useInAppHost()

  // A roadmap/lesson screen can launch a focus run with its own subject.
  const launch = (loc.state ?? {}) as { topic?: string; goal?: string | null }

  const [session, setSession] = useState<FocusSession | null>(null)
  const [seconds, setSeconds] = useState(DEFAULT_MINUTES * 60)
  const [minutes, setMinutes] = useState(DEFAULT_MINUTES)
  const [topic] = useState(launch.topic ?? '')
  const [running, setRunning] = useState(false)
  const [busy, setBusy] = useState(false)
  const [startSheetOpen, setStartSheetOpen] = useState(false)
  const [stopConfirmOpen, setStopConfirmOpen] = useState(false)
  const [todaySeconds, setTodaySeconds] = useState<number | null>(null)
  const tickRef = useRef<number | undefined>(undefined)
  // Read by the unmount cleanup, which must not re-run on every tick.
  const liveRef = useRef<{ session: FocusSession | null; elapsed: number }>({
    session: null, elapsed: 0,
  })

  const elapsed = session ? session.plannedSeconds - seconds : 0
  liveRef.current = { session, elapsed }

  // Today's total, for the footer note.
  useEffect(() => {
    getFocusSummary()
      .then((s) => setTodaySeconds(s.todaySeconds))
      .catch(() => setTodaySeconds(null))   // non-critical: the note just hides
  }, [session?.status])

  const patch = useCallback(
    async (id: string, body: { status?: FocusStatus; elapsedSeconds?: number }) => {
      try {
        return await updateFocusSession(id, body)
      } catch (e) {
        toast.show(errorMessage(e, 'ذخیرهٔ جلسه ناموفق بود.'))
        return null
      }
    },
    [toast],
  )

  // Countdown.
  useEffect(() => {
    if (!running) return
    tickRef.current = window.setInterval(() => setSeconds((s) => Math.max(0, s - 1)), 1000)
    return () => window.clearInterval(tickRef.current)
  }, [running])

  // Periodic checkpoint so a closed tab doesn't lose the whole run.
  useEffect(() => {
    if (!running || !session) return
    const t = window.setInterval(() => {
      void patch(session.id, { elapsedSeconds: liveRef.current.elapsed })
    }, CHECKPOINT_MS)
    return () => window.clearInterval(t)
  }, [running, session, patch])

  // Leaving mid-session shouldn't silently discard it: checkpoint on unmount.
  useEffect(() => () => {
    const { session: s, elapsed: e } = liveRef.current
    if (s && s.status === 'running') void updateFocusSession(s.id, { elapsedSeconds: e }).catch(() => {})
  }, [])

  // Auto-finish at zero — the one path that awards XP.
  useEffect(() => {
    if (seconds !== 0 || !running || !session) return
    setRunning(false)
    void (async () => {
      const done = await patch(session.id, {
        status: 'completed', elapsedSeconds: session.plannedSeconds,
      })
      if (!done) return
      setSession(done)
      toast.show('جلسه تمرکز کامل شد 🎉')
      done.awards.forEach(applyAward)
    })()
  }, [seconds, running, session, patch, toast, applyAward])

  async function begin(selectedMinutes: number) {
    if (busy) return
    const cleanTopic = topic.trim() || 'مطالعهٔ آزاد'
    setMinutes(selectedMinutes)
    setSeconds(selectedMinutes * 60)
    setBusy(true)
    try {
      const created = await startFocusSession(cleanTopic, launch.goal ?? null, selectedMinutes * 60)
      setSession(created)
      setSeconds(created.plannedSeconds)
      setRunning(true)
      setStartSheetOpen(false)
    } catch (e) {
      toast.showRetry(errorMessage(e, 'شروع جلسه ناموفق بود.'), () => void begin(selectedMinutes))
    } finally {
      setBusy(false)
    }
  }

  async function stop() {
    if (!session || busy) return
    window.clearInterval(tickRef.current)
    setRunning(false)
    setBusy(true)
    const ended = await patch(session.id, { status: 'abandoned', elapsedSeconds: elapsed })
    setBusy(false)
    if (ended) {
      setSession(null)
      setSeconds(minutes * 60)
      toast.show('جلسه تمرکز پایان یافت')
    }
  }

  const done = session?.status === 'completed'

  // ---- setup: no session yet -------------------------------------------------
  if (!session) {
    return (
      <Box className="ta-focus-shell" sx={{ display: 'flex', flexDirection: 'column', minHeight: 'calc(100svh - 118px)' }}>
        <AppHeader title="تایمر" />

        {/* Centred as a group in the space left below the sticky header,
            rather than packed at the top with dead space underneath. */}
        <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'stretch', justifyContent: 'center', gap: '20px' }}>
          <Box component="img" src={pandaTimerDesk} alt="پاندا پشت میز مطالعه، کنار ساعت و کتاب‌ها" sx={{ width: 240, maxWidth: '100%', height: 'auto', display: 'block', mx: 'auto' }} />

          <PrimaryButton onClick={() => setStartSheetOpen(true)} disabled={busy}>
            شروع تایمر
          </PrimaryButton>

          {/* A plain link, not a script-driven navigation: the TWA hands
              unknown schemes to Android, which opens the Flutter activity. */}
          {inApp && (
            <SecondaryButton href={APP_BLOCKER_URL}>
              مسدودسازی برنامه‌ها
            </SecondaryButton>
          )}

          {todaySeconds != null && todaySeconds > 0 && (
            <Typography sx={{ m: 0, p: '12px 14px', borderRadius: '15px', backgroundColor: tokens.aquaPale, color: tokens.muted, fontSize: 11, textAlign: 'center' }}>
              امروز {toFa(Math.round(todaySeconds / 60))} دقیقه تمرکز داشتی.
            </Typography>
          )}
        </Box>

        <FocusStartSheet
          open={startSheetOpen}
          busy={busy}
          onClose={() => { if (!busy) setStartSheetOpen(false) }}
          onChooseMinutes={(selectedMinutes) => void begin(selectedMinutes)}
        />
      </Box>
    )
  }

  // ---- live session ----------------------------------------------------------
  return (
    <Box
      className="ta-focus-shell"
      sx={{ display: 'flex', flexDirection: 'column', minHeight: 'calc(100svh - 118px)', textAlign: 'center' }}
    >
      <AppHeader title="تایمر" />

      {/* Centred as a group in the space left below the sticky header,
          rather than packed at the top with dead space underneath. */}
      <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'stretch', justifyContent: 'center', gap: '18px' }}>
        <Box component="img" src={pandaTimerDesk} alt="پاندا پشت میز مطالعه، کنار ساعت و کتاب‌ها" sx={{ width: 240, maxWidth: '100%', height: 'auto', display: 'block', mx: 'auto' }} />

        {/* The Figma timer is a bordered card readout, not a dashboard dial. */}
        <Box
          className="ta-focus-ring"
          sx={{
            width: '100%',
            // 64px cap is for the plain running readout (32px number + 16px
            // padding top/bottom = exactly 64px). The "کامل شد" label only
            // shows once done, so it needs the room back then.
            maxHeight: done ? undefined : 64,
            display: 'grid',
            placeItems: 'center',
            position: 'relative',
            borderRadius: '8px',
            border: `1px solid ${tokens.border}`,
            backgroundColor: tokens.surface,
            py: done ? '18px' : '16px',
            boxSizing: 'border-box',
          }}
        >
          <Box className="ta-focus-time" sx={{ position: 'relative', zIndex: 2 }}>
            <Typography component="strong" dir="ltr" role="timer" aria-live="off" sx={{ display: 'block', fontSize: 32, lineHeight: 1, fontWeight: 500, letterSpacing: '0.08em', fontVariantNumeric: 'tabular-nums', color: tokens.primary2 }}>
              {mmss(seconds)}
            </Typography>
            {done && (
              <Typography sx={{ display: 'block', mt: '10px', color: tokens.teal, fontSize: 13, fontWeight: 800 }}>
                کامل شد
              </Typography>
            )}
          </Box>
        </Box>

        {done ? (
          <PrimaryButton
            onClick={() => {
              setSession(null)
              setSeconds(minutes * 60)
            }}
          >
            جلسهٔ تازه
          </PrimaryButton>
        ) : (
          <DangerButton
            className="ta-focus-controls"
            onClick={() => setStopConfirmOpen(true)}
            disabled={busy}
            sx={{
              bgcolor: tokens.error,
              color: '#fff',
              border: 'none',
              '&:hover': { bgcolor: tokens.error },
            }}
          >
            اتمام زمان :(
          </DangerButton>
        )}

        {/* <Typography className="ta-focus-note" sx={{ m: 0, p: '12px 14px', borderRadius: '15px', backgroundColor: tokens.aquaPale, color: tokens.muted, fontSize: 11 }}>
          با کامل کردن این جلسه، روند پیوسته امروزت حفظ می‌شود.
        </Typography> */}
      </Box>

      <FocusStopSheet
        open={stopConfirmOpen}
        busy={busy}
        onConfirm={() => { setStopConfirmOpen(false); void stop() }}
        onContinue={() => { if (!busy) setStopConfirmOpen(false) }}
      />
    </Box>
  )
}
