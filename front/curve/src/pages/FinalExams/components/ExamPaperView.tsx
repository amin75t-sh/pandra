import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'
import { ApiError } from '../../../shared/api/client'
import {
  finishAttempt, pauseAttempt, resumeAttempt, saveFlags, type FinalExamAttempt,
} from '../../../shared/api/finalExamApi'
import { clockNow, faScore, formatClock, minutesFa } from '../../../shared/api/finalExamMappers'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'
import { AuthedImage } from './AuthedImage'
import { iconBtnSx } from './tones'
import { FootBar, Icon, IconTile, OutlineButton, ScreenBar, Sheet, SheetHead, SolidButton } from './ui'

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.')

/** The exam as it is sat: every question on one scrolling paper, answers on
 * real paper, a clock that stops on «مکث». Nothing here reveals an answer. */
export function ExamPaperView({ attempt, onChange }: { attempt: FinalExamAttempt; onChange: (a: FinalExamAttempt) => void }) {
  const nav = useNavigate()
  const [sheet, setSheet] = useState<'jump' | 'end' | 'exit' | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [flags, setFlags] = useState<string[]>(attempt.flags)
  // the server's remaining time and when it arrived; the clock ticks from there
  const [base, setBase] = useState({ remaining: attempt.remainingSeconds ?? 0, at: Date.now() })
  const [now, setNow] = useState(() => Date.now())
  const timeUpShown = useRef(false)

  useEffect(() => { setBase({ remaining: attempt.remainingSeconds ?? 0, at: Date.now() }) }, [attempt])
  useEffect(() => { setFlags(attempt.flags) }, [attempt.flags])
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [])

  const paused = attempt.pausedAt !== null
  const duration = (attempt.durationMinutes ?? 0) * 60
  const left = clockNow(base.remaining, base.at, now, paused)
  const visible = attempt.questions.filter((q) => !q.underReview)

  useEffect(() => {
    if (left === 0 && duration > 0 && !paused && !timeUpShown.current) {
      timeUpShown.current = true
      setSheet('end')
    }
  }, [left, duration, paused])

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    try { await fn() } catch (e) { setError(message(e)) } finally { setBusy(false) }
  }

  const toggleFlag = (qid: string) => {
    const next = flags.includes(qid) ? flags.filter((f) => f !== qid) : [...flags, qid]
    setFlags(next)                       // optimistic: a flag is a note to self
    saveFlags(attempt.id, next).catch(() => setFlags(flags))
  }

  const pause = () => run(async () => onChange(await pauseAttempt(attempt.id)))
  const resume = () => run(async () => onChange(await resumeAttempt(attempt.id)))
  const leave = () => run(async () => {
    if (!paused) await pauseAttempt(attempt.id)        // keep the time left for later
    nav('/app/final-exams')
  })
  const finish = () => run(async () => { onChange(await finishAttempt(attempt.id)); setSheet(null) })

  const jump = (qid: string) => {
    setSheet(null)
    window.setTimeout(() => document.getElementById(`q-${qid}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 250)
  }

  const progress = duration > 0 ? Math.round((left / duration) * 100) : 0

  return (
    <>
      <ScreenBar>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', p: '6px 8px' }}>
          <Box component="button" type="button" aria-label="خروج" onClick={() => setSheet('exit')} sx={iconBtnSx}><Icon name="close" size={22} /></Box>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography component="h1" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>{attempt.titleFa} — {attempt.sessionLabel}</Typography>
            <Typography sx={{ fontSize: 12, color: tokens.muted }}>{toFa(visible.length)} سؤال · {faScore(attempt.maxTotal)} نمره</Typography>
          </Box>
          <OutlineButton onClick={pause} disabled={busy} sx={{ minHeight: 44, borderRadius: '12px', fontSize: 13, px: '12px' }}>
            <Icon name="pause" size={16} />مکث
          </OutlineButton>
        </Box>
        {duration > 0 && (
          <Box sx={{ p: '0 16px 12px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between' }}>
              <Typography sx={{ fontSize: 12, color: tokens.muted, display: 'flex', alignItems: 'center', gap: '4px' }}><Icon name="clock" size={16} />وقت باقی‌مونده</Typography>
              <Typography role="timer" aria-label={`زمان باقی‌مانده: ${minutesFa(left)}`}
                sx={{ fontSize: 26, fontWeight: 800, lineHeight: 1.1, fontVariantNumeric: 'tabular-nums', color: left === 0 ? tokens.error : tokens.fg }}>
                {left === 0 ? 'وقت تموم شد' : toFa(formatClock(left))}
              </Typography>
            </Box>
            <Box sx={{ height: 6, borderRadius: '3px', bgcolor: tokens.surfaceSunk, overflow: 'hidden' }}>
              <Box sx={{ width: `${progress}%`, height: '100%', borderRadius: '3px', bgcolor: tokens.warning, transition: 'width 1s linear' }} />
            </Box>
          </Box>
        )}
      </ScreenBar>

      <Box component="main" sx={{ flex: 1, p: '14px 16px 24px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <Box sx={{ display: 'flex', gap: '10px', alignItems: 'center', bgcolor: tokens.infoPale, borderRadius: '14px', p: '10px 12px', fontSize: 12, lineHeight: 1.7, color: tokens.infoText }}>
          <Box sx={{ display: 'flex', color: tokens.info, flexShrink: 0 }}><Icon name="paper" size={18} /></Box>
          <Box component="span" sx={{ flex: 1 }}>مثل جلسه‌ی واقعی، جواب‌ها رو روی کاغذ بنویس. همه‌ی سؤال‌ها همین‌جا پشت سر هم هستن. زمان امتحان جزو تمرکز امروزت حساب می‌شه.</Box>
        </Box>
        {error && <Typography role="alert" sx={{ color: tokens.error, fontSize: 13 }}>{error}</Typography>}

        {attempt.questions.map((q, i) => {
          const flagged = flags.includes(q.id)
          return (
            <Box key={q.id} component="article" id={`q-${q.id}`} sx={{
              bgcolor: tokens.surface, borderRadius: '20px', p: '14px 16px', display: 'flex', flexDirection: 'column', gap: '10px',
              scrollMarginTop: '150px', minWidth: 0,
              border: flagged ? `1.5px solid ${tokens.warning}` : `1px solid ${tokens.border}`,
            }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <Box component="span" sx={{ width: 30, height: 30, borderRadius: '15px', bgcolor: tokens.accentStrong, color: tokens.accentOn, fontSize: 13, fontWeight: 800, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>{toFa(q.label || i + 1)}</Box>
                <Typography component="span" sx={{ fontSize: 12, color: tokens.muted, flex: 1 }}>بارم {faScore(q.maxScore)}</Typography>
                {!q.underReview && (
                  <Box component="button" type="button" onClick={() => toggleFlag(q.id)} aria-pressed={flagged}
                    aria-label={`علامت برای بعد، سؤال ${toFa(q.label)}`}
                    sx={{
                      minHeight: 36, px: '10px', borderRadius: '10px', fontFamily: 'inherit', fontSize: 12, fontWeight: 700, cursor: 'pointer',
                      display: 'flex', alignItems: 'center', gap: '4px',
                      ...(flagged
                        ? { bgcolor: tokens.warningSoft, border: `1px solid ${tokens.warning}`, color: tokens.warningText }
                        : { bgcolor: tokens.surface, border: `1px solid ${tokens.borderStrong}`, color: tokens.muted }),
                    }}>
                    <Icon name="flag" size={16} />{flagged ? 'علامت خورده' : 'علامت'}
                  </Box>
                )}
              </Box>
              {q.underReview
                ? <Typography sx={{ fontSize: 13, color: tokens.muted }}>این سؤال به خاطر گزارش اشتباه در حال بررسی است؛ از نمره‌ات حذف شده.</Typography>
                : (
                  <>
                    <Box sx={{ overflowX: 'auto', maxWidth: '100%' }}><MarkdownText sx={{ fontSize: 18, lineHeight: 2.1 }}>{q.bodyMd}</MarkdownText></Box>
                    {q.figures.map((f, k) => <AuthedImage key={f} path={f} alt={`شکل ${toFa(k + 1)} سؤال ${toFa(q.label)}`} />)}
                  </>
                )}
            </Box>
          )
        })}

        <SolidButton onClick={() => setSheet('end')}><Icon name="check" size={18} />همه رو نوشتم، پایان امتحان</SolidButton>
      </Box>

      <FootBar>
        <Box sx={{ display: 'flex', gap: '10px' }}>
          <OutlineButton onClick={() => setSheet('jump')} sx={{ flex: 1, fontSize: 14 }}>
            <Icon name="list" size={18} />فهرست سؤال‌ها
            {flags.length > 0 && <Box component="span" sx={{ fontSize: 11, fontWeight: 800, color: tokens.warningText, bgcolor: tokens.warningSoft, borderRadius: '8px', px: '6px' }}>{toFa(flags.length)} علامت</Box>}
          </OutlineButton>
          <SolidButton onClick={() => setSheet('end')} sx={{ flex: 1, fontSize: 14 }}><Icon name="check" size={18} />پایان امتحان</SolidButton>
        </Box>
      </FootBar>

      {paused && (
        <Box role="dialog" aria-modal="true" aria-label="امتحان متوقف شد" sx={{
          position: 'fixed', inset: 0, zIndex: 1300, bgcolor: tokens.accentStrong, color: tokens.accentOn,
          display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '14px', p: '32px', textAlign: 'center',
        }}>
          <Box sx={{ color: tokens.warningLight }}><Icon name="pause" size={48} /></Box>
          <Typography component="h2" sx={{ m: 0, fontSize: 20, fontWeight: 800 }}>امتحان متوقف شد</Typography>
          <Typography sx={{ fontSize: 14, lineHeight: 1.8, opacity: 0.85 }}>
            تایمر روی {toFa(formatClock(left))} نگه داشته شده. سؤال‌ها تا وقتی برگردی پنهان می‌مونن.
          </Typography>
          <Box component="button" type="button" onClick={resume} disabled={busy} sx={{
            minHeight: 52, minWidth: 200, border: 'none', borderRadius: '16px', bgcolor: tokens.warningLight, color: '#1F2A26',
            fontFamily: 'inherit', fontSize: 15, fontWeight: 800, cursor: 'pointer',
          }}>
            {busy ? <CircularProgress size={18} sx={{ color: 'inherit' }} /> : 'ادامه‌ی امتحان'}
          </Box>
          <Box component="button" type="button" onClick={() => nav('/app/final-exams')} sx={{ minHeight: 44, border: 'none', bgcolor: 'transparent', color: 'inherit', opacity: 0.85, fontFamily: 'inherit', fontSize: 13, cursor: 'pointer' }}>
            بعداً ادامه می‌دم
          </Box>
        </Box>
      )}

      <Sheet open={sheet !== null} onClose={() => setSheet(null)} label={sheet === 'jump' ? 'برو به سؤال' : sheet === 'end' ? 'پایان امتحان' : 'خروج'}>
        {sheet === 'jump' && (
          <>
            <SheetHead title="برو به سؤال" />
            <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(6, minmax(0, 1fr))', gap: '8px', justifyItems: 'center' }}>
              {attempt.questions.map((q) => {
                const fl = flags.includes(q.id)
                return (
                  <Box key={q.id} component="button" type="button" onClick={() => jump(q.id)} aria-label={`سؤال ${toFa(q.label)}${fl ? '، علامت‌دار' : ''}`}
                    sx={{
                      width: 44, height: 44, borderRadius: '22px', fontFamily: 'inherit', fontSize: 14, fontWeight: 700, cursor: 'pointer',
                      ...(fl
                        ? { bgcolor: tokens.warningSoft, border: `2px solid ${tokens.warning}`, color: tokens.warningText }
                        : { bgcolor: tokens.surface, border: `1.5px solid ${tokens.borderStrong}`, color: tokens.fg }),
                    }}>
                    {toFa(q.label)}
                  </Box>
                )
              })}
            </Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 12, color: tokens.muted }}>
              <Box component="span" sx={{ width: 10, height: 10, borderRadius: '5px', bgcolor: tokens.warning }} />علامت زدی برای بعد
            </Box>
          </>
        )}
        {sheet === 'end' && (
          <>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
              <IconTile size={44} tone={left === 0 && duration > 0 ? 'warning' : 'pale'}><Icon name="exam" size={22} /></IconTile>
              <SheetHead title={left === 0 && duration > 0 ? 'وقت امتحان تموم شد' : 'امتحان رو تموم کنی؟'} />
            </Box>
            <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '8px' }}>
              <Box sx={{ bgcolor: tokens.bg, borderRadius: '14px', p: '10px 12px', display: 'flex', flexDirection: 'column' }}>
                <Typography component="span" sx={{ fontSize: 18, fontWeight: 800 }}>{duration > 0 ? minutesFa(left) : '—'}</Typography>
                <Typography component="span" sx={{ fontSize: 12, color: tokens.muted }}>هنوز وقت داری</Typography>
              </Box>
              <Box sx={{ bgcolor: tokens.bg, borderRadius: '14px', p: '10px 12px', display: 'flex', flexDirection: 'column' }}>
                <Typography component="span" sx={{ fontSize: 18, fontWeight: 800 }}>{toFa(flags.length)} سؤال</Typography>
                <Typography component="span" sx={{ fontSize: 12, color: tokens.muted }}>علامت زدی برای بعد</Typography>
              </Box>
            </Box>
            <Typography sx={{ fontSize: 13, lineHeight: 1.8, color: tokens.muted }}>بعد از پایان، پاسخ رسمی همه‌ی سؤال‌ها باز می‌شه و دیگه نمی‌تونی به امتحان برگردی.</Typography>
            {error && <Typography role="alert" sx={{ color: tokens.error, fontSize: 13 }}>{error}</Typography>}
            <Box sx={{ display: 'flex', gap: '10px' }}>
              <OutlineButton onClick={() => setSheet(null)} sx={{ flex: 1, fontSize: 14 }}>{left === 0 && duration > 0 ? 'یه نگاه دیگه' : 'ادامه‌ی امتحان'}</OutlineButton>
              <SolidButton onClick={finish} disabled={busy} sx={{ flex: 1, fontSize: 14 }}>
                {busy ? <CircularProgress size={18} sx={{ color: 'inherit' }} /> : 'پایان و دیدن جواب‌ها'}
              </SolidButton>
            </Box>
          </>
        )}
        {sheet === 'exit' && (
          <>
            <SheetHead title="از امتحان بیرون بری؟"
              sub={`امتحان با همین وقت باقی‌مونده (${toFa(formatClock(left))}) نگه داشته می‌شه و هر وقت برگردی از همین‌جا ادامه می‌دی.`} />
            <Box sx={{ display: 'flex', gap: '10px' }}>
              <OutlineButton onClick={() => setSheet(null)} sx={{ flex: 1, fontSize: 14 }}>بمون</OutlineButton>
              <SolidButton onClick={leave} disabled={busy} sx={{ flex: 1, fontSize: 14 }}>خروج</SolidButton>
            </Box>
          </>
        )}
      </Sheet>
    </>
  )
}
