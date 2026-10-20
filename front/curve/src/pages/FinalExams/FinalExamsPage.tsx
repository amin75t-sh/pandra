import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'
import { ApiError } from '../../shared/api/client'
import {
  getFinalExamCatalog, pickFreeExam, startChapterAttempt, startExamAttempt,
  type CatalogSubject, type FinalExamAttempt, type FinalExamCatalog, type Track,
} from '../../shared/api/finalExamApi'
import { TRACK_LABELS, examBadge, formatScore, trackOfField, trackSuffix } from '../../shared/api/finalExamMappers'
import { useAuth } from '../../shared/hooks/useAuth'
import { AppIcon } from '../../shared/icons/AppIcon'
import { tokens, radii } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { getFinalExamTrack, saveFinalExamTrack } from '../../utils/storage'

import { FreePickDialog } from './components/FreePickDialog'

const TRACKS: (Track | null)[] = [null, 'riazi', 'tajrobi', 'ensani']

function errorText(e: unknown): string {
  if (e instanceof ApiError && e.code === 'FINAL_EXAM_DISABLED') return 'این بخش هنوز فعال نشده است.'
  return e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.'
}

const chip = (on: boolean) => ({
  flex: 'none', height: 34, px: '14px', borderRadius: '17px', fontFamily: 'inherit', fontSize: 13, fontWeight: 700,
  border: `1px solid ${on ? tokens.accent : tokens.border}`, backgroundColor: on ? tokens.accent : tokens.surface,
  color: on ? tokens.accentOn : tokens.fg, cursor: 'pointer',
})

export function FinalExamsPage() {
  const nav = useNavigate()
  const { user } = useAuth()
  // No chip picked on this device yet → start on the learner's own رشته, not «همه».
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
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [pick, setPick] = useState<{ examId: string; subjectTitle: string; sessionLabel: string } | null>(null)
  const [tabs, setTabs] = useState<Record<string, 'exams' | 'chapters'>>({})

  const trackRef = useRef(track)

  useEffect(() => {
    trackRef.current = track
    let alive = true
    setCatalog(null); setError(null)
    getFinalExamCatalog(track).then((c) => alive && setCatalog(c)).catch((e) => alive && setError(errorText(e)))
    return () => { alive = false }
  }, [track])

  /** Refetch without blanking the page (after a pick, or when the catalog is stale). */
  const reload = () => {
    const forTrack = track
    return getFinalExamCatalog(forTrack)
      .then((c) => { if (trackRef.current === forTrack) setCatalog(c) })
      .catch(() => { /* keep the current catalog */ })
  }

  const pickTrack = (t: Track | null) => { setTrack(t); saveFinalExamTrack(t) }

  const open = async (key: string, start: () => Promise<FinalExamAttempt>) => {
    setBusy(key); setError(null)
    try {
      const a = await start()
      nav(`/app/final-exams/attempts/${a.id}`)
    } catch (e) {
      if (e instanceof ApiError && e.code === 'FREE_PICK_AVAILABLE') {
        const subj = catalog?.subjects.find((x) => x.exams.some((ex) => ex.id === key))
        const ex = subj?.exams.find((x) => x.id === key)
        if (subj && ex) setPick({ examId: ex.id, subjectTitle: subj.titleFa, sessionLabel: ex.sessionLabel })
        else void reload()
        return
      }
      if (e instanceof ApiError && e.status === 409 && (e.code === 'ALREADY_SUBSCRIBED' || e.code === 'FREE_PICK_USED')) {
        void reload()   // the catalog was stale; ALREADY_SUBSCRIBED then simply opens, so no error for it
        if (e.code === 'ALREADY_SUBSCRIBED') return
      }
      // 402 already opened the upgrade sheet (client.ts); nothing to add here.
      if (!(e instanceof ApiError && e.status === 402)) setError(errorText(e))
    } finally { setBusy(null) }
  }

  return (
    <Box sx={{ px: '16px', pt: '16px' }}>
      <Typography component="h1" sx={{ m: 0, fontSize: 20, fontWeight: 900, color: tokens.fg }}>امتحان نهایی</Typography>
      <Typography sx={{ fontSize: 12.5, color: tokens.muted, mt: '4px', mb: '14px' }}>
        سؤال‌های واقعی امتحان‌های نهایی سال‌های قبل، با پاسخ رسمی و توضیح قدم‌به‌قدم
      </Typography>

      <Box role="radiogroup" aria-label="رشته" sx={{ display: 'flex', gap: '8px', overflowX: 'auto', mb: '16px' }}>
        {TRACKS.map((t) => (
          <Box key={t ?? 'all'} component="button" type="button" role="radio" aria-checked={track === t}
            onClick={() => pickTrack(t)} sx={chip(track === t)}>
            {t ? TRACK_LABELS[t] : 'همه'}
          </Box>
        ))}
      </Box>

      {error && <Typography sx={{ color: tokens.error, fontSize: 13, mb: '12px' }}>{error}</Typography>}
      {!catalog && !error && <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 200 }}><CircularProgress /></Box>}
      {catalog && catalog.subjects.length === 0 && (
        <Typography sx={{ color: tokens.muted, fontSize: 13 }}>هنوز امتحانی برای این رشته منتشر نشده است.</Typography>
      )}

      {catalog?.subjects.map((s: CatalogSubject) => {
        const tab = tabs[s.subject] ?? 'exams'
        return (
          <Box component="section" key={s.subject} sx={{ mb: '22px' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '10px' }}>
              <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800, color: tokens.fg }}>{s.titleFa}</Typography>
              <Box sx={{ display: 'flex', gap: '6px' }}>
                {(['exams', 'chapters'] as const).map((t) => (
                  <Box key={t} component="button" type="button" aria-pressed={tab === t}
                    onClick={() => setTabs((x) => ({ ...x, [s.subject]: t }))} sx={{ ...chip(tab === t), height: 30, fontSize: 12 }}>
                    {t === 'exams' ? 'امتحان‌ها' : 'فصل‌ها'}
                  </Box>
                ))}
              </Box>
            </Box>

            {tab === 'exams' && s.canPickFree && (
              <Typography sx={{ fontSize: 11.5, color: tokens.muted, mb: '8px' }}>یک امتحان از این درس را رایگان انتخاب کن.</Typography>
            )}

            {tab === 'exams' && s.exams.map((e) => {
              const badge = examBadge(e)
              return (
                <Box key={e.id} component="button" type="button" disabled={busy !== null}
                  onClick={() => (s.canPickFree && e.locked)
                    ? setPick({ examId: e.id, subjectTitle: s.titleFa, sessionLabel: e.sessionLabel })
                    : open(e.id, () => startExamAttempt(e.id))}
                  sx={{
                    width: '100%', display: 'flex', alignItems: 'center', gap: '12px', p: '12px', mb: '8px',
                    textAlign: 'start', fontFamily: 'inherit', cursor: 'pointer',
                    backgroundColor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px`,
                  }}>
                  <Box sx={{ width: 36, height: 36, borderRadius: '10px', display: 'grid', placeItems: 'center', flex: 'none',
                    backgroundColor: badge === 'locked' ? tokens.surfaceSunk : tokens.accentPale,
                    color: badge === 'locked' ? tokens.muted : tokens.accent }}>
                    <AppIcon name={badge === 'locked' ? 'lock' : 'book'} sx={{ '& svg': { width: 18, height: 18 } }} />
                  </Box>
                  <Box sx={{ flex: 1, minWidth: 0 }}>
                    <Typography sx={{ fontSize: 14, fontWeight: 700, color: tokens.fg }}>
                      {e.sessionLabel}
                      {trackSuffix(e, s.exams) && (
                        <Box component="span" sx={{ fontSize: 12, fontWeight: 600, color: tokens.muted }}> · {trackSuffix(e, s.exams)}</Box>
                      )}
                    </Typography>
                    <Typography sx={{ fontSize: 11.5, color: tokens.muted }}>
                      {toFa(e.questionCount)} سؤال · {toFa(e.durationMinutes)} دقیقه
                      {e.lastAttempt?.gradedAt ? ` · آخرین نمره ${toFa(formatScore(e.lastAttempt.totalScore))}` : ''}
                    </Typography>
                  </Box>
                  {badge === 'free' && <Typography sx={{ fontSize: 11, fontWeight: 800, color: tokens.accent }}>رایگان</Typography>}
                  {badge === 'pick' && <Typography sx={{ fontSize: 11, fontWeight: 800, color: tokens.accent }}>رایگانِ تو</Typography>}
                  {busy === e.id ? <CircularProgress size={16} /> : <AppIcon name="chevron" sx={{ color: tokens.accent, '& svg': { width: 14, height: 14 } }} />}
                </Box>
              )
            })}

            {tab === 'chapters' && s.chaptersLocked && (
              <Typography sx={{ fontSize: 12, color: tokens.muted, mb: '8px' }}>
                تمرین فصلی مخصوص مشترک‌هاست؛ سؤال‌های نهایی هر فصل از همهٔ دوره‌ها کنار هم.
              </Typography>
            )}
            {tab === 'chapters' && (s.chapters.length === 0
              ? <Typography sx={{ color: tokens.muted, fontSize: 13 }}>فصل‌بندی این درس هنوز آماده نیست.</Typography>
              : s.chapters.map((c) => {
                const key = `${s.subject}:${c.chapter}`
                return (
                  <Box key={key} component="button" type="button" disabled={busy !== null}
                    onClick={() => open(key, () => startChapterAttempt(s.subject, c.chapter))}
                    sx={{
                      width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'space-between', p: '12px', mb: '8px',
                      fontFamily: 'inherit', cursor: 'pointer', backgroundColor: tokens.surface,
                      border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px`,
                    }}>
                    <Typography sx={{ fontSize: 14, fontWeight: 700, color: tokens.fg, display: 'flex', alignItems: 'center', gap: '6px' }}>
                      {s.chaptersLocked && <AppIcon name="lock" sx={{ '& svg': { width: 14, height: 14 } }} />}
                      فصل {toFa(c.chapter)}
                    </Typography>
                    <Typography sx={{ fontSize: 12, color: tokens.muted }}>
                      {busy === key ? '…' : `${toFa(c.questionCount)} سؤال`}
                    </Typography>
                  </Box>
                )
              }))}
          </Box>
        )
      })}

      <FreePickDialog open={pick !== null} subjectTitle={pick?.subjectTitle ?? ''}
        sessionLabel={pick?.sessionLabel ?? ''} busy={busy !== null}
        onClose={() => setPick(null)}
        onConfirm={() => {
          const p = pick
          if (!p) return
          setPick(null)
          open(p.examId, async () => {
            await pickFreeExam(p.examId)
            void reload()   // the pick is permanent, so the catalog is stale even if the start fails
            return startExamAttempt(p.examId)
          })
        }} />
    </Box>
  )
}
