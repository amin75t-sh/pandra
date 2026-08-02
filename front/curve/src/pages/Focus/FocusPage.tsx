import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Typography, CircularProgress } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { IconButton } from '../../shared/components/IconButton'
import { PrimaryButton, SecondaryButton, DangerButton } from '../../shared/components/Buttons'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useToast } from '../../shared/components/Toast'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useRovingTabs } from '../../shared/hooks/useRovingTabs'
import { useUserProgress } from '../../shared/context/ProgressProvider'
import { errorMessage } from '../../shared/api/client'
import {
  startFocusSession, updateFocusSession, getFocusSummary,
} from '../../shared/api/accountApi'
import type { FocusSession, FocusStatus } from '../../shared/api/accountApi'
import { mmss } from '../../utils/format'
import { toFa } from '../../utils/faDigits'

/** Session lengths the student can pick before starting. */
const LENGTH_CHOICES = [15, 25, 45]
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
  const nav = useNavigate()
  const loc = useLocation()
  const toast = useToast()
  const { applyAward } = useUserProgress()
  useDocumentTitle('تمرکز')

  // A roadmap/lesson screen can launch a focus run with its own subject.
  const launch = (loc.state ?? {}) as { topic?: string; goal?: string | null }

  const [session, setSession] = useState<FocusSession | null>(null)
  const [seconds, setSeconds] = useState(DEFAULT_MINUTES * 60)
  const [minutes, setMinutes] = useState(DEFAULT_MINUTES)
  const [topic, setTopic] = useState(launch.topic ?? '')
  const [running, setRunning] = useState(false)
  const [busy, setBusy] = useState(false)
  const [todaySeconds, setTodaySeconds] = useState<number | null>(null)
  const tickRef = useRef<number | undefined>(undefined)
  // Read by the unmount cleanup, which must not re-run on every tick.
  const liveRef = useRef<{ session: FocusSession | null; elapsed: number }>({
    session: null, elapsed: 0,
  })

  const elapsed = session ? session.plannedSeconds - seconds : 0
  liveRef.current = { session, elapsed }

  function chooseMinutes(i: number) {
    const m = LENGTH_CHOICES[i]
    setMinutes(m)
    setSeconds(m * 60)
  }
  const lengthRadios = useRovingTabs(LENGTH_CHOICES.length, chooseMinutes)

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

  async function begin() {
    if (busy) return
    const cleanTopic = topic.trim() || 'مطالعهٔ آزاد'
    setBusy(true)
    try {
      const created = await startFocusSession(cleanTopic, launch.goal ?? null, minutes * 60)
      setSession(created)
      setSeconds(created.plannedSeconds)
      setRunning(true)
    } catch (e) {
      toast.showRetry(errorMessage(e, 'شروع جلسه ناموفق بود.'), () => void begin())
    } finally {
      setBusy(false)
    }
  }

  async function toggle() {
    if (!session || busy) return
    const next: FocusStatus = running ? 'paused' : 'running'
    setRunning(!running)
    const updated = await patch(session.id, { status: next, elapsedSeconds: elapsed })
    if (updated) setSession(updated)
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
        <Box component="header" sx={{ display: 'flex', alignItems: 'center', minHeight: 48, mb: 1 }}>
          <IconButton icon="back" aria-label="بازگشت" variant="plain" onClick={() => nav(-1)} />
        </Box>

        <Box sx={{ textAlign: 'center', mt: '10px' }}>
          <Typography component="h1" sx={{ m: 0, fontSize: 21, fontWeight: 800 }}>
            جلسهٔ تمرکز
          </Typography>
          <Typography sx={{ m: '6px 0 0', color: tokens.muted, fontSize: 13 }}>
            موضوع و مدت را انتخاب کن و شروع کن.
          </Typography>
        </Box>

        <Box sx={{ mt: '28px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <Box
            component="input"
            aria-label="موضوع جلسه"
            placeholder="موضوع (مثلاً ریاضی — تابع)"
            value={topic}
            onChange={(e) => setTopic((e.target as HTMLInputElement).value)}
            sx={{
              height: 50,
              border: `1px solid ${tokens.border}`,
              borderRadius: '15px',
              px: '15px',
              backgroundColor: '#ffffff',
              color: tokens.fg,
              fontFamily: 'inherit',
              fontSize: 14,
              outline: 'none',
              '&:focus-visible': { borderColor: tokens.teal },
            }}
          />

          <Box
            ref={lengthRadios.containerRef}
            role="radiogroup"
            aria-label="مدت جلسه"
            sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px' }}
          >
            {LENGTH_CHOICES.map((m, i) => {
              const active = m === minutes
              return (
                <Box
                  key={m}
                  component="button"
                  type="button"
                  role="radio"
                  aria-checked={active}
                  tabIndex={active ? 0 : -1}
                  onKeyDown={(e) => lengthRadios.onKeyDown(e, i)}
                  onClick={() => chooseMinutes(i)}
                  sx={{
                    minHeight: 48,
                    border: `1px solid ${active ? tokens.teal : tokens.border}`,
                    borderRadius: '14px',
                    backgroundColor: active ? tokens.aquaSoft : '#ffffff',
                    color: active ? '#0b5f59' : tokens.fg,
                    fontFamily: 'inherit',
                    fontSize: 13,
                    fontWeight: active ? 800 : 600,
                    cursor: 'pointer',
                    '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                  }}
                >
                  {toFa(m)} دقیقه
                </Box>
              )
            })}
          </Box>

          <PrimaryButton onClick={begin} disabled={busy}>
            {busy ? <CircularProgress size={22} color="inherit" /> : 'شروع جلسه'}
          </PrimaryButton>
        </Box>

        {todaySeconds != null && todaySeconds > 0 && (
          <Typography sx={{ m: 'auto 20px 3px', p: '12px 14px', borderRadius: '15px', backgroundColor: tokens.aquaPale, color: tokens.muted, fontSize: 11, textAlign: 'center' }}>
            امروز {toFa(Math.round(todaySeconds / 60))} دقیقه تمرکز داشتی.
          </Typography>
        )}
      </Box>
    )
  }

  // ---- live session ----------------------------------------------------------
  const ringPct = Math.max(0, Math.min(100, (seconds / session.plannedSeconds) * 100))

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
          {session.topic}
        </Typography>
        {session.goal && (
          <Typography sx={{ m: '6px 0 0', color: tokens.muted }}>{session.goal}</Typography>
        )}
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
          <Typography component="strong" dir="ltr" role="timer" aria-live="off" sx={{ display: 'block', fontSize: 44, lineHeight: 1, letterSpacing: '-0.03em', fontVariantNumeric: 'tabular-nums' }}>
            {mmss(seconds)}
          </Typography>
          <Typography sx={{ display: 'block', mt: '10px', color: done ? tokens.teal : tokens.muted, fontSize: 13, fontWeight: done ? 800 : 400 }}>
            {done ? 'کامل شد' : running ? 'تمرکز کن' : 'مکث'}
          </Typography>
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
        <Box className="ta-focus-controls" sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
          <SecondaryButton
            startIcon={<AppIcon name={running ? 'pause' : 'play'} sx={{ '& svg': { width: 19, height: 19 } }} />}
            onClick={toggle}
            disabled={busy}
          >
            {running ? 'توقف' : 'ادامه'}
          </SecondaryButton>
          <DangerButton
            startIcon={<AppIcon name="stop" sx={{ '& svg': { width: 19, height: 19 } }} />}
            onClick={stop}
            disabled={busy}
          >
            پایان
          </DangerButton>
        </Box>
      )}

      <Typography className="ta-focus-note" sx={{ m: 'auto 20px 3px', p: '12px 14px', borderRadius: '15px', backgroundColor: tokens.aquaPale, color: tokens.muted, fontSize: 11 }}>
        با کامل کردن این جلسه، روند پیوسته امروزت حفظ می‌شود.
      </Typography>
    </Box>
  )
}
