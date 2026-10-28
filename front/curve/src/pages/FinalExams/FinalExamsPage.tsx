import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'
import { ApiError } from '../../shared/api/client'
import {
  getFinalExamCatalog, getMyAttempts, pickFreeExam, startChapterAttempt, startExamAttempt,
  type AttemptStatus, type AttemptSummary, type CatalogExam, type CatalogSubject, type FinalExamAttempt,
  type FinalExamCatalog, type Track,
} from '../../shared/api/finalExamApi'
import {
  attemptLine, examTag, examTagLabel, faScore, freeChip, trackOfField, trackSuffix, type ExamTag,
} from '../../shared/api/finalExamMappers'
import { BackHeader } from '../../shared/components/AppHeader'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { tokens } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { getFinalExamTrack, saveFinalExamTrack } from '../../utils/storage'
import type { Tone } from './components/tones'
import { Icon, IconTile, Note, OutlineButton, Sheet, SheetHead, SolidButton, Tag, TextButton } from './components/ui'
import { SubjectIcon } from '../../shared/icons/LineIcon'

const FIELD_OF_TRACK: Record<Track, string> = { riazi: 'ریاضی و فیزیک', tajrobi: 'علوم تجربی', ensani: 'علوم انسانی' }
const TRACK_GLYPH: Record<Track, string> = { riazi: 'math', tajrobi: 'biology', ensani: 'philosophy' }

const TAG_TONE: Record<ExamTag, Tone> = {
  progress: 'warning', done: 'success', free: 'solid', pick: 'solid', claim: 'solid', locked: 'neutral', open: 'neutral',
}

function errorText(e: unknown): string {
  if (e instanceof ApiError && e.code === 'FINAL_EXAM_DISABLED') return 'این بخش هنوز فعال نشده است.'
  return e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.'
}

/** What a sheet needs to know about the learner's attempt at one exam. */
interface AttemptInfo {
  id: string
  examId: string | null
  title: string
  status: AttemptStatus
  durationMinutes: number | null
  remainingSeconds: number | null
  flagCount: number
  totalScore: number
  maxTotal: number
  unreviewedMistakes: number
}

type SheetState =
  | { type: 'start'; examId: string; title: string; meta: string; subject: string; claim: boolean }
  | { type: 'resume'; attempt: AttemptInfo; restart?: boolean }
  | { type: 'done'; attempt: AttemptInfo }
  | { type: 'lock'; subject: string; chapters?: boolean }
  | { type: 'tracks' }

const examTitle = (s: Pick<CatalogSubject, 'titleFa'>, e: Pick<CatalogExam, 'sessionLabel'>) => `${s.titleFa} — ${e.sessionLabel}`

const fromSummary = (a: AttemptSummary): AttemptInfo => ({
  id: a.id, examId: a.examId, title: `${a.titleFa} — ${a.sessionLabel ?? ''}`, status: a.status,
  durationMinutes: a.durationMinutes,
  remainingSeconds: a.remainingSeconds, flagCount: a.flagCount, totalScore: a.totalScore,
  maxTotal: a.maxTotal, unreviewedMistakes: a.unreviewedMistakes,
})

const segSx = (on: boolean, h = 44) => ({
  minHeight: h, border: 'none', borderRadius: '10px', fontFamily: 'inherit', fontSize: 13, cursor: 'pointer',
  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '4px',
  ...(on
    ? { bgcolor: tokens.surface, color: tokens.fg, fontWeight: 800, boxShadow: '0 1px 2px rgba(31,42,38,0.12)' }
    : { bgcolor: 'transparent', color: tokens.muted, fontWeight: 500 }),
})

const cardSx = {
  width: '100%', p: '12px 14px', border: `1px solid ${tokens.border}`, borderRadius: '18px', bgcolor: tokens.surface,
  fontFamily: 'inherit', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '10px', textAlign: 'start',
} as const

export function FinalExamsPage() {
  const nav = useNavigate()
  const { user } = useAuth()
  useDocumentTitle('امتحان نهایی')
  // No track picked on this device yet → start on the learner's own رشته.
  const [track, setTrack] = useState<Track | null>(() => {
    const saved = getFinalExamTrack()
    return saved !== undefined ? saved : trackOfField(user?.field)
  })
  const field = user?.field
  useEffect(() => {
    // the profile can arrive after the first render
    if (getFinalExamTrack() === undefined && field) setTrack(trackOfField(field))
  }, [field])

  const [catalog, setCatalog] = useState<FinalExamCatalog | null>(null)
  const [mine, setMine] = useState<AttemptSummary[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [list, setList] = useState<'all' | 'mine'>('all')
  const [openSubject, setOpenSubject] = useState<string | null>(null)
  const [tab, setTab] = useState<'exams' | 'chapters'>('exams')
  const [sheet, setSheet] = useState<SheetState | null>(null)
  const trackRef = useRef(track)

  const load = useCallback((forTrack: Track | null, blank: boolean) => {
    if (blank) { setCatalog(null); setError(null) }
    return Promise.all([getFinalExamCatalog(forTrack), getMyAttempts()])
      .then(([c, m]) => {
        if (trackRef.current !== forTrack) return
        setCatalog(c); setMine(m.attempts)
        setOpenSubject((cur) => cur ?? c.subjects[0]?.subject ?? null)
      })
      .catch((e) => { if (blank) setError(errorText(e)) })
  }, [])

  useEffect(() => { trackRef.current = track; void load(track, true) }, [track, load])

  const pickTrack = (t: Track | null) => { setTrack(t); saveFinalExamTrack(t); setOpenSubject(null); setSheet(null) }

  const go = (a: FinalExamAttempt | { id: string }) => nav(`/app/final-exams/attempts/${a.id}`)

  /** Run a start; FREE_PICK_AVAILABLE and stale catalogs end in a fresh catalog, 402 in the upgrade sheet. */
  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    try { await fn() } catch (e) {
      if (e instanceof ApiError && e.status === 409) void load(track, false)
      // 402 already opened the upgrade sheet (client.ts); nothing to add here.
      if (!(e instanceof ApiError && (e.status === 402 || e.code === 'ALREADY_SUBSCRIBED'))) setError(errorText(e))
      setSheet(null)
    } finally { setBusy(false) }
  }

  const startExam = (examId: string, claim: boolean) => run(async () => {
    if (claim) {
      await pickFreeExam(examId)
      void load(track, false)   // the pick is permanent, so the catalog is stale even if the start fails
    }
    go(await startExamAttempt(examId))
  })

  const pickExam = (s: CatalogSubject, e: CatalogExam) => {
    const tag = examTag(e, s)
    const last = e.lastAttempt
    if (last) {
      const info: AttemptInfo = {
        id: last.id, examId: e.id, title: examTitle(s, e), status: last.status, durationMinutes: e.durationMinutes,
        remainingSeconds: last.remainingSeconds, flagCount: last.flagCount, totalScore: last.totalScore,
        maxTotal: last.maxTotal || e.totalScore, unreviewedMistakes: last.unreviewedMistakes,
      }
      setSheet(last.status === 'in_progress' ? { type: 'resume', attempt: info } : { type: 'done', attempt: info })
    } else if (tag === 'locked') {
      setSheet({ type: 'lock', subject: s.titleFa })
    } else {
      setSheet({
        type: 'start', examId: e.id, title: examTitle(s, e), subject: s.titleFa, claim: tag === 'claim',
        meta: `${toFa(e.questionCount)} سؤال · ${toFa(e.durationMinutes)} دقیقه`,
      })
    }
  }

  const pickChapter = (s: CatalogSubject, chapter: number) => {
    if (s.chaptersLocked) { setSheet({ type: 'lock', subject: 'تمرین فصلی', chapters: true }); return }
    void run(async () => go(await startChapterAttempt(s.subject, chapter)))
  }

  const inProgress = mine.filter((a) => a.status === 'in_progress')
  const gradeLabel = user?.grade ? `${user.grade} ` : ''
  const heading = track ? `درس‌های ${gradeLabel}${FIELD_OF_TRACK[track]}` : `درس‌های ${gradeLabel}همه‌ی رشته‌ها`

  return (
    <Box>
      <BackHeader title="امتحان نهایی" onBack={() => nav('/app/home')} />

      <Box sx={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
        <Box>
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>نمونه سؤال واقعی سال‌های قبل، با پاسخ رسمی</Typography>
          <Typography component="p" sx={{ m: 0, fontSize: 15, fontWeight: 800, color: tokens.fg }}>{heading}</Typography>
        </Box>

        <Box role="tablist" aria-label="نمایش" sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '4px', bgcolor: tokens.surfaceSunk, borderRadius: '14px', p: '4px' }}>
          <Box component="button" type="button" role="tab" aria-selected={list === 'all'} onClick={() => setList('all')} sx={segSx(list === 'all')}>همه‌ی امتحان‌ها</Box>
          <Box component="button" type="button" role="tab" aria-selected={list === 'mine'} onClick={() => setList('mine')} sx={segSx(list === 'mine')}>
            امتحان‌هایی که دادی
            {mine.length > 0 && (
              <Box component="span" sx={{ fontSize: 11, fontWeight: 800, bgcolor: tokens.surface, color: tokens.accentStrong, border: `1px solid ${tokens.border}`, borderRadius: '8px', px: '6px' }}>
                {toFa(mine.length)}
              </Box>
            )}
          </Box>
        </Box>

        {error && <Typography role="alert" sx={{ color: tokens.error, fontSize: 13 }}>{error}</Typography>}
        {!catalog && !error && <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 200 }}><CircularProgress /></Box>}

        {catalog && list === 'mine' && (
          <Box component="section" aria-label="امتحان‌هایی که دادی" sx={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {mine.length === 0 && (
              <Typography sx={{ fontSize: 13, color: tokens.muted, textAlign: 'center', p: '20px 8px' }}>
                هنوز امتحانی ندادی. از «همه‌ی امتحان‌ها» یکی رو شروع کن.
              </Typography>
            )}
            {mine.map((a) => {
              const info = fromSummary(a)
              const done = a.status !== 'in_progress'
              return (
                <Box key={a.id} component="button" type="button" sx={cardSx}
                  onClick={() => setSheet(done ? { type: 'done', attempt: info } : { type: 'resume', attempt: info })}>
                  <IconTile tone={done ? 'pale' : 'warning'}><SubjectIcon subject={a.subject} size={22} /></IconTile>
                  <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '3px' }}>
                    <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{info.title}</Typography>
                    <Typography sx={{ fontSize: 12, color: tokens.muted }}>{attemptLine(a)}</Typography>
                  </Box>
                  <Box component="span" sx={{
                    flexShrink: 0, minHeight: 36, px: '12px', borderRadius: '10px', fontSize: 13, fontWeight: 800,
                    display: 'flex', alignItems: 'center',
                    ...(done ? { bgcolor: tokens.accentSoft, color: tokens.accentStrong } : { bgcolor: tokens.accentStrong, color: tokens.accentOn }),
                  }}>
                    {a.status === 'graded' ? `${faScore(a.totalScore)} از ${faScore(a.maxTotal)}` : done ? 'تصحیح' : 'ادامه'}
                  </Box>
                </Box>
              )
            })}
            {mine.length > 0 && <Typography sx={{ fontSize: 12, color: tokens.muted, textAlign: 'center', p: '4px' }}>جدیدترین‌ها بالا هستن</Typography>}
          </Box>
        )}

        {catalog && list === 'all' && (
          <>
            {inProgress.length > 0 && (
              <Box component="section" aria-labelledby="fe-recent" sx={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <Typography id="fe-recent" component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, color: tokens.fg }}>ادامه بده</Typography>
                {inProgress.map((a) => (
                  <Box key={a.id} component="button" type="button" onClick={() => setSheet({ type: 'resume', attempt: fromSummary(a) })}
                    sx={{ ...cardSx, minHeight: 64, border: `1.5px solid ${tokens.warning}` }}>
                    <IconTile tone="warning" size={44}><Icon name="clock" size={22} /></IconTile>
                    <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '1px' }}>
                      <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{fromSummary(a).title}</Typography>
                      <Typography sx={{ fontSize: 12, color: tokens.muted }}>{attemptLine(a)}</Typography>
                    </Box>
                    <Box component="span" sx={{ minHeight: 36, px: '12px', borderRadius: '10px', fontSize: 12, fontWeight: 800, display: 'flex', alignItems: 'center', gap: '4px', bgcolor: tokens.accentStrong, color: tokens.accentOn }}><Icon name="play" size={14} />ادامه</Box>
                  </Box>
                ))}
              </Box>
            )}

            {catalog.subjects.length === 0 && (
              <Typography sx={{ color: tokens.muted, fontSize: 13 }}>هنوز امتحانی برای این رشته منتشر نشده است.</Typography>
            )}

            <Box component="section" aria-label="درس‌ها" sx={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {catalog.subjects.map((s) => (
                <SubjectCard key={s.subject} s={s} open={openSubject === s.subject} tab={tab} busy={busy}
                  onToggle={() => { setOpenSubject(openSubject === s.subject ? null : s.subject); setTab('exams') }}
                  onTab={setTab} onExam={(e) => pickExam(s, e)} onChapter={(c) => pickChapter(s, c)} />
              ))}
            </Box>

            <Box component="button" type="button" onClick={() => setSheet({ type: 'tracks' })}
              sx={{ alignSelf: 'center', minHeight: 44, border: 'none', bgcolor: 'transparent', fontFamily: 'inherit', fontSize: 13, fontWeight: 700, color: tokens.accent, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Icon name="compass" size={18} />امتحان‌های رشته‌های دیگه
            </Box>
          </>
        )}
      </Box>

      <ExamSheets sheet={sheet} busy={busy} track={track}
        onClose={() => setSheet(null)} onSheet={setSheet}
        onStart={startExam}
        onResume={(a) => go(a)}
        onRestart={(a) => a.examId && run(async () => go(await startExamAttempt(a.examId!)))}
        onChat={(a) => nav(`/app/final-exams/attempts/${a.id}/chat`)}
        onPlans={() => nav('/app/plans')}
        onTrack={pickTrack} />
    </Box>
  )
}

function SubjectCard({ s, open, tab, busy, onToggle, onTab, onExam, onChapter }: {
  s: CatalogSubject; open: boolean; tab: 'exams' | 'chapters'; busy: boolean
  onToggle: () => void; onTab: (t: 'exams' | 'chapters') => void
  onExam: (e: CatalogExam) => void; onChapter: (chapter: number) => void
}) {
  const chip = freeChip(s)
  const graded = s.exams.filter((e) => e.lastAttempt?.gradedAt)
  const last = graded[0]?.lastAttempt
  const unreviewed = s.exams.reduce((n, e) => n + (e.lastAttempt?.unreviewedMistakes ?? 0), 0)
  const meta = last
    ? `آخرین نمره ${faScore(last.totalScore)}${unreviewed ? ` · ${toFa(unreviewed)} اشتباه مرورنشده` : ''}`
    : `${toFa(s.exams.length)} امتحان`
  const panelId = `fe-subject-${s.subject}`
  return (
    <Box sx={{ bgcolor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: '18px', overflow: 'hidden' }}>
      <Box component="button" type="button" onClick={onToggle} aria-expanded={open} aria-controls={panelId}
        sx={{ width: '100%', minHeight: 60, p: '10px 12px', border: 'none', bgcolor: 'transparent', fontFamily: 'inherit', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '12px', textAlign: 'start' }}>
        <IconTile size={44}><SubjectIcon subject={s.subject} size={24} /></IconTile>
        <Box sx={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '2px' }}>
          <Typography component="h2" sx={{ m: 0, fontSize: 15, fontWeight: 800, color: tokens.fg }}>{s.titleFa}</Typography>
          <Typography sx={{ fontSize: 12, color: tokens.muted }}>{meta}</Typography>
        </Box>
        {chip && <Tag tone={s.canPickFree ? 'pale' : 'neutral'}>{chip}</Tag>}
        <Box sx={{ display: 'flex', color: tokens.muted, transition: 'transform .15s', transform: open ? 'rotate(180deg)' : 'none' }}><Icon name="chevron" size={18} /></Box>
      </Box>

      {open && (
        <Box id={panelId} sx={{ borderTop: `1px solid ${tokens.border}`, p: '10px 12px 12px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <Box role="tablist" sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '2px', bgcolor: tokens.surfaceSunk, borderRadius: '10px', p: '3px' }}>
            <Box component="button" type="button" role="tab" aria-selected={tab === 'exams'} onClick={() => onTab('exams')} sx={{ ...segSx(tab === 'exams', 36), borderRadius: '8px' }}>امتحان‌ها</Box>
            <Box component="button" type="button" role="tab" aria-selected={tab === 'chapters'} onClick={() => onTab('chapters')} sx={{ ...segSx(tab === 'chapters', 36), borderRadius: '8px' }}>تمرین فصلی</Box>
          </Box>

          {tab === 'exams' && s.exams.map((e) => {
            const tag = examTag(e, s)
            const label = examTagLabel(tag, e)
            const suffix = trackSuffix(e, s.exams)
            return (
              <Box key={e.id} component="button" type="button" disabled={busy} onClick={() => onExam(e)}
                sx={{ ...cardSx, minHeight: 56, p: '8px 10px', borderRadius: '14px' }}>
                <IconTile size={34} tone={tag === 'locked' ? 'neutral' : tag === 'progress' ? 'warning' : 'pale'}>
                  <Icon name={tag === 'locked' ? 'lock' : tag === 'done' ? 'trophy' : tag === 'progress' ? 'clock' : 'exam'} size={18} />
                </IconTile>
                <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '1px' }}>
                  <Typography sx={{ fontSize: 14, fontWeight: 700, color: tokens.fg }}>
                    {e.sessionLabel}{suffix && <Box component="span" sx={{ fontSize: 12, fontWeight: 600, color: tokens.muted }}> · {suffix}</Box>}
                  </Typography>
                  <Typography sx={{ fontSize: 12, color: tokens.muted }}>{toFa(e.questionCount)} سؤال · {toFa(e.durationMinutes)} دقیقه</Typography>
                </Box>
                {label && <Tag tone={TAG_TONE[tag]}>{label}</Tag>}
              </Box>
            )
          })}

          {tab === 'chapters' && (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <Typography sx={{ fontSize: 12, color: tokens.muted, lineHeight: 1.7, display: 'flex', alignItems: 'center', gap: '6px' }}><Box component="span" sx={{ color: tokens.accent, display: 'flex' }}><Icon name="layers" size={16} /></Box>سؤال‌های نهایی همه‌ی سال‌ها، دسته‌بندی‌شده بر اساس فصل.</Typography>
              {s.chapters.length === 0
                ? <Typography sx={{ color: tokens.muted, fontSize: 13 }}>فصل‌بندی این درس هنوز آماده نیست.</Typography>
                : (
                  <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: '6px' }}>
                    {s.chapters.map((c) => (
                      <Box key={c.chapter} component="button" type="button" disabled={busy} onClick={() => onChapter(c.chapter)}
                        sx={{ minHeight: 56, border: `1px solid ${tokens.border}`, borderRadius: '12px', bgcolor: tokens.bg, fontFamily: 'inherit', cursor: 'pointer', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '1px' }}>
                        <Typography component="span" sx={{ fontSize: 13, fontWeight: 700, color: tokens.fg }}>فصل {toFa(c.chapter)}</Typography>
                        <Typography component="span" sx={{ fontSize: 11, color: tokens.muted }}>{toFa(c.questionCount)} سؤال</Typography>
                      </Box>
                    ))}
                  </Box>
                )}
              {s.chaptersLocked && (
                <Box component="button" type="button" onClick={() => onChapter(s.chapters[0]?.chapter ?? 1)}
                  sx={{ minHeight: 44, border: `1px dashed ${tokens.borderStrong}`, borderRadius: '12px', bgcolor: 'transparent', color: tokens.accentStrong, fontFamily: 'inherit', fontSize: 13, fontWeight: 700, cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '6px' }}>
                  <Icon name="lock" size={16} />تمرین فصلی با اشتراک باز می‌شه
                </Box>
              )}
            </Box>
          )}
        </Box>
      )}
    </Box>
  )
}

function ExamSheets({ sheet, busy, track, onClose, onSheet, onStart, onResume, onRestart, onChat, onPlans, onTrack }: {
  sheet: SheetState | null; busy: boolean; track: Track | null
  onClose: () => void; onSheet: (s: SheetState) => void
  onStart: (examId: string, claim: boolean) => void
  onResume: (a: AttemptInfo) => void; onRestart: (a: AttemptInfo) => void; onChat: (a: AttemptInfo) => void
  onPlans: () => void; onTrack: (t: Track | null) => void
}) {
  const label = sheet && 'title' in sheet ? sheet.title : sheet && 'attempt' in sheet ? sheet.attempt.title : 'امتحان نهایی'
  return (
    <Sheet open={sheet !== null} onClose={onClose} label={label}>
      {sheet?.type === 'start' && (
        <>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <IconTile size={48}><SubjectIcon subject={sheet.subject} size={26} /></IconTile>
            <SheetHead title={sheet.title} sub={sheet.meta} />
          </Box>
          <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0, display: 'flex', flexDirection: 'column', gap: '10px', fontSize: 13, color: tokens.muted, lineHeight: 1.7 }}>
            <Box component="li" sx={{ display: 'flex', gap: '10px' }}><Box sx={{ color: tokens.accent, mt: '3px' }}><Icon name="clock" size={18} /></Box>با زدن «شروع»، تایمر بلافاصله راه می‌افته.</Box>
            <Box component="li" sx={{ display: 'flex', gap: '10px' }}><Box sx={{ color: tokens.accent, mt: '3px' }}><Icon name="paper" size={18} /></Box>جواب‌ها رو روی کاغذ بنویس؛ بعد از «پایان امتحان» پاسخ رسمی و توضیح هر سؤال باز می‌شه.</Box>
          </Box>
          {sheet.claim && (
            <Note>
              <Box component="span" sx={{ display: 'flex', gap: '8px', alignItems: 'flex-start' }}>
                <Box component="span" sx={{ display: 'flex', mt: '3px' }}><Icon name="gift" size={18} /></Box>
                <span>این امتحان، <b>امتحان رایگانِ {sheet.subject}</b> تو می‌شه و بعداً نمی‌تونی عوضش کنی.</span>
              </Box>
            </Note>
          )}
          <Box sx={{ display: 'flex', gap: '10px' }}>
            <OutlineButton onClick={onClose} sx={{ flex: 1 }}>بعداً</OutlineButton>
            <SolidButton disabled={busy} onClick={() => onStart(sheet.examId, sheet.claim)} sx={{ flex: 2 }}>
              {busy ? <CircularProgress size={18} sx={{ color: 'inherit' }} /> : sheet.claim ? 'شروع امتحان رایگان' : 'شروع امتحان'}
            </SolidButton>
          </Box>
        </>
      )}

      {sheet?.type === 'resume' && (
        <>
          <SheetHead title={sheet.attempt.title} sub={`نیمه‌کاره · ${attemptLine(sheet.attempt)}`} />
          {!sheet.restart ? (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <SolidButton onClick={() => onResume(sheet.attempt)}><Icon name="play" size={18} />ادامه از همین‌جا</SolidButton>
              <TextButton onClick={() => onSheet({ ...sheet, restart: true })} sx={{ gap: '6px' }}><Icon name="restart" size={16} />از اول شروع کن</TextButton>
            </Box>
          ) : (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <Note>علامت‌ها پاک می‌شه و تایمر دوباره از {sheet.attempt.durationMinutes ? `${toFa(sheet.attempt.durationMinutes)} دقیقه` : 'اول'} شروع می‌شه. امتحان رایگان دیگه‌ای مصرف نمی‌شه.</Note>
              <Box sx={{ display: 'flex', gap: '10px' }}>
                <OutlineButton onClick={() => onSheet({ ...sheet, restart: false })} sx={{ flex: 1, fontSize: 14 }}>نه، ادامه می‌دم</OutlineButton>
                <SolidButton disabled={busy} onClick={() => onRestart(sheet.attempt)} sx={{ flex: 1, fontSize: 14 }}>از اول شروع کن</SolidButton>
              </Box>
            </Box>
          )}
        </>
      )}

      {sheet?.type === 'done' && (
        <>
          <SheetHead title={sheet.attempt.title} sub={sheet.attempt.status === 'graded' ? 'تموم‌شده' : 'تموم‌شده · هنوز تصحیح نکردی'} />
          {sheet.attempt.status === 'graded' && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: '12px', bgcolor: tokens.accentPale, borderRadius: '16px', p: '12px 14px' }}>
              <Box sx={{ color: tokens.accentStrong, display: 'flex' }}><Icon name="trophy" size={28} /></Box>
              <Box sx={{ display: 'flex', alignItems: 'baseline', gap: '4px' }}>
                <Typography component="span" sx={{ fontSize: 30, fontWeight: 900, color: tokens.accentStrong }}>{faScore(sheet.attempt.totalScore)}</Typography>
                <Typography component="span" sx={{ fontSize: 13, color: tokens.muted }}>از {faScore(sheet.attempt.maxTotal)}</Typography>
              </Box>
              <Typography sx={{ flex: 1, fontSize: 13, lineHeight: 1.7, color: tokens.fg }}>
                {sheet.attempt.unreviewedMistakes > 0
                  ? <><b>{toFa(sheet.attempt.unreviewedMistakes)} اشتباه</b> هنوز مرور نشده</>
                  : 'همه‌ی اشتباه‌ها رو مرور کردی'}
              </Typography>
            </Box>
          )}
          {sheet.attempt.unreviewedMistakes > 0 && <SolidButton onClick={() => onChat(sheet.attempt)}><Icon name="target" size={18} />مرور اشتباه‌ها با پاندا</SolidButton>}
          <Box sx={{ display: 'flex', gap: '10px' }}>
            {sheet.attempt.status === 'graded'
              ? <OutlineButton onClick={() => onResume(sheet.attempt)} sx={{ flex: 1, minHeight: 48, fontSize: 14 }}>نتیجه و جواب‌ها</OutlineButton>
              : <SolidButton onClick={() => onResume(sheet.attempt)} sx={{ flex: 1, minHeight: 48, fontSize: 14 }}>تصحیح جواب‌ها</SolidButton>}
            <OutlineButton disabled={busy} onClick={() => onRestart(sheet.attempt)} sx={{ flex: 1, minHeight: 48, fontSize: 14 }}><Icon name="restart" size={16} />دوباره امتحان بده</OutlineButton>
          </Box>
          <Typography sx={{ fontSize: 12, color: tokens.muted, textAlign: 'center' }}>دوباره دادن همین امتحان، امتحان رایگان دیگه‌ای مصرف نمی‌کنه.</Typography>
        </>
      )}

      {sheet?.type === 'lock' && (
        <>
          <IconTile tone="neutral" size={48}><Icon name="lock" size={24} /></IconTile>
          <SheetHead title="با اشتراک باز می‌شه"
            sub={sheet.chapters
              ? 'تمرین فصلی همه‌ی درس‌ها، به‌علاوه‌ی همه‌ی امتحان‌های نهایی، در اشتراک‌ها هست.'
              : `امتحان رایگانِ ${sheet.subject} رو استفاده کردی. بقیه‌ی امتحان‌های این درس با اشتراک باز می‌شن.`} />
          <Box sx={{ display: 'flex', gap: '10px' }}>
            <OutlineButton onClick={onClose} sx={{ flex: 1 }}>بستن</OutlineButton>
            <SolidButton onClick={onPlans} sx={{ flex: 2 }}>دیدن پلن‌ها</SolidButton>
          </Box>
        </>
      )}

      {sheet?.type === 'tracks' && (
        <>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <IconTile size={44}><Icon name="compass" size={22} /></IconTile>
            <SheetHead title="امتحان‌های کدوم رشته؟" />
          </Box>
          <Box role="radiogroup" aria-label="رشته" sx={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {(['riazi', 'tajrobi', 'ensani', null] as (Track | null)[]).map((t) => (
              <Box key={t ?? 'all'} component="button" type="button" role="radio" aria-checked={track === t} onClick={() => onTrack(t)}
                sx={{ ...cardSx, minHeight: 52, justifyContent: 'space-between', ...(track === t ? { border: `2px solid ${tokens.accent}`, bgcolor: tokens.accentPale } : {}) }}>
                <Box component="span" sx={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <IconTile size={32}><SubjectIcon subject={t ? TRACK_GLYPH[t] : 'subject_default'} size={18} /></IconTile>
                  <Typography component="span" sx={{ fontSize: 14, fontWeight: 700, color: tokens.fg }}>{t ? FIELD_OF_TRACK[t] : 'همه‌ی رشته‌ها'}</Typography>
                </Box>
                {track === t && <Box sx={{ color: tokens.accent, display: 'flex' }}><Icon name="check" size={18} /></Box>}
              </Box>
            ))}
          </Box>
        </>
      )}
    </Sheet>
  )
}
