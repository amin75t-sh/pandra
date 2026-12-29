import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, CircularProgress, Drawer, InputBase, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { useToast } from '../../../shared/components/Toast'
import { errorMessage } from '../../../shared/api/client'
import { listSessions, deleteSession } from '../../../shared/api/tutorApi'
import type { ChatSession, SubjectInfo } from '../../../shared/api/tutorApi'
import { toHistoryRow, filterBySubject } from '../historyMappers'
import { toFa } from '../../../utils/faDigits'
import { SubjectTabs } from './SubjectTabs'
import { SubjectGrid } from './SubjectGrid'

export interface TutorHistorySheetProps {
  open: boolean
  /** `list` shows the history; `new` shows the subject picker. */
  mode: 'list' | 'new'
  subjects: SubjectInfo[]
  /** True for primary learners: no field grouping, only ready primary subjects. */
  primary?: boolean
  /** The learner's field (رشته): the new-chat picker lists its subjects first. */
  field?: string | null
  activeSessionId: string | null
  onClose: () => void
  onModeChange: (mode: 'list' | 'new') => void
  /** The full session — the page needs `subject`, which the messages
   *  endpoint does not return. */
  onPickSession: (session: ChatSession) => void
  onPickSubject: (subject: string) => void
  onDeleted: (sessionId: string) => void
  /** Bump to force a refetch (a new message changed the ordering). */
  reloadKey: number
}

/**
 * Copy for the empty row list. Three distinct causes, not one: no chats at
 * all, a search that matched nothing, or a subject chip that matched nothing.
 * The subject filter takes precedence over the search text — when both are
 * active and the result is empty, it would be wrong to blame the query alone,
 * since clearing the subject chip (with the same query) might still find rows.
 */
function emptyHistoryMessage(query: string, subjectFilter: string | null): string {
  if (subjectFilter) return 'در این درس گفتگویی نداری.'
  if (query) return 'گفتگویی با این عبارت پیدا نشد.'
  return 'هنوز گفتگویی نداری. یکی بساز!'
}

/**
 * Every conversation in one flat list, newest-used first.
 *
 * The subject is a chip on each row and a filter above them — not a level of
 * nesting. Nesting chats under subject tabs would make a student recall which
 * subject yesterday's chat belonged to before they could find it.
 *
 * Search runs server-side (titles + message text) and is debounced; the subject
 * chips filter the fetched rows client-side, which is instant and correct
 * because the list is one page of the user's own chats.
 */
export function TutorHistorySheet({
  open, mode, subjects, field, primary = false, activeSessionId, onClose, onModeChange,
  onPickSession, onPickSubject, onDeleted, reloadKey,
}: TutorHistorySheetProps) {
  const toast = useToast()
  // `toast`'s identity from context is expected to be stable (ToastProvider
  // memoizes its value), but the search effect below must not depend on that
  // staying true forever: reading `toast.show` through a ref, and never
  // listing `toast` in the effect's own deps, means a provider regression
  // can't turn every failed (or even successful) fetch into a re-render →
  // re-fetch loop against the sessions endpoint.
  const toastRef = useRef(toast)
  useEffect(() => { toastRef.current = toast }, [toast])

  const [sessions, setSessions] = useState<ChatSession[]>([])
  const [loading, setLoading] = useState(false)
  const [query, setQuery] = useState('')
  const [subjectFilter, setSubjectFilter] = useState<string | null>(null)
  const [confirmId, setConfirmId] = useState<string | null>(null)

  // Debounced server-side search. `subject` stays client-side so the chips
  // never cost a round-trip.
  useEffect(() => {
    if (!open || mode !== 'list') return
    let cancelled = false
    setLoading(true)
    const t = window.setTimeout(() => {
      listSessions({ q: query })
        .then((r) => { if (!cancelled) setSessions(r.sessions) })
        .catch((e: unknown) => {
          if (!cancelled) toastRef.current.show(errorMessage(e, 'بارگذاری گفتگوها ناموفق بود.'))
        })
        .finally(() => { if (!cancelled) setLoading(false) })
    }, query ? 300 : 0)
    return () => { cancelled = true; window.clearTimeout(t) }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `toast` is read
    // through `toastRef`, not captured here, so it must stay out of this list.
  }, [open, mode, query, reloadKey])

  useEffect(() => { if (!open) setConfirmId(null) }, [open])

  const remove = useCallback(async (id: string) => {
    try {
      await deleteSession(id)
      setSessions((prev) => prev.filter((s) => s.id !== id))
      setConfirmId(null)
      onDeleted(id)
    } catch (e: unknown) {
      toast.show(errorMessage(e, 'حذف گفتگو ناموفق بود.'))
    }
  }, [onDeleted, toast])

  const rows = filterBySubject(sessions, subjectFilter).map((s) => toHistoryRow(s))

  const chips: SubjectInfo[] = [
    { subject: 'همه', subject_en: 'all', available: true },
    ...(subjects.length ? subjects.filter((s) => s.available) :
      [...new Set(sessions.map(s=>s.subject))].map(subject=>({subject,subject_en:subject,available:true}))),
  ]

  return (
    <Drawer
      anchor="bottom"
      open={open}
      onClose={onClose}
      aria-labelledby="tutor-history-title"
      slotProps={{
        paper: {
          sx: {
            width: '100%', maxWidth: 430, maxHeight: '85svh', mx: 'auto',
            borderTopLeftRadius: '24px', borderTopRightRadius: '24px',
            overflow: 'hidden', bgcolor: tokens.bg,
            display: 'flex', flexDirection: 'column',
          },
        },
      }}
    >
      <Box sx={{ px: '20px', pt: '12px', pb: '10px', borderBottom: `1px solid ${tokens.border}` }}>
        <Box aria-hidden="true" sx={{ width: 40, height: 4, borderRadius: 2, bgcolor: tokens.border, mx: 'auto', mb: '12px' }} />
        <Box sx={{ display: 'grid', gridTemplateColumns: '36px 1fr 36px', alignItems: 'center', gap: '8px' }}>
          <Box
            component="button"
            type="button"
            aria-label="بستن گفتگوها"
            onClick={onClose}
            sx={{
              width: 34, height: 34, border: `1px solid ${tokens.border}`, borderRadius: '11px',
              bgcolor: tokens.surface, color: tokens.navySoft, fontSize: 20, lineHeight: 1,
              cursor: 'pointer',
              '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
            }}
          >
            ×
          </Box>
          <Typography
            id="tutor-history-title"
            component="h2"
            sx={{ m: 0, fontSize: 15, fontWeight: 900, textAlign: 'center' }}
          >
            {mode === 'new' ? 'تغییر درس' : 'گفتگوهای من'}
          </Typography>
          {mode === 'new' ? (
            // Back out of the subject picker to the list — the only path back
            // once «گفتگوی جدید» has switched the sheet into `new` mode.
            <Box
              component="button"
              type="button"
              aria-label="بازگشت"
              onClick={() => onModeChange('list')}
              sx={{
                width: 34, height: 34, display: 'grid', placeItems: 'center',
                border: `1px solid ${tokens.border}`, borderRadius: '11px',
                bgcolor: tokens.surface, color: tokens.navySoft, cursor: 'pointer',
                '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
              }}
            >
              <AppIcon name="back" sx={{ '& svg': { width: 16, height: 16 } }} />
            </Box>
          ) : (
            <Box aria-hidden="true" />
          )}
        </Box>
      </Box>

      {mode === 'new' ? (
        <Box sx={{ p: '20px', overflowY: 'auto' }}>
          <Typography sx={{ color: tokens.muted, fontSize: 12.5, mb: '14px', lineHeight: 1.9 }}>
            از اینجا به بعد با کتاب درس جدید ادامه می‌دیم. پیام‌های قبلی سر جاشون می‌مونن.
          </Typography>
          <SubjectGrid subjects={subjects} field={field} primary={primary} onPick={onPickSubject} />
        </Box>
      ) : (
        <Box sx={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
          <Box sx={{ px: '20px', pt: '14px' }}>
            <Box
              component="button"
              type="button"
              onClick={() => onModeChange('new')}
              sx={{
                width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center',
                gap: '8px', py: '12px', mb: '14px', borderRadius: '14px', border: 'none',
                bgcolor: tokens.tealDark, color: tokens.accentOn, cursor: 'pointer',
                fontFamily: 'inherit', fontSize: 13.5, fontWeight: 800,
                '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
              }}
            >
              <AppIcon name="plus" sx={{ '& svg': { width: 17, height: 17 } }} />
              گفتگوی جدید
            </Box>

            <Box sx={{
              display: 'flex', alignItems: 'center', gap: '8px', px: '12px', mb: '14px',
              border: `1px solid ${tokens.border}`, borderRadius: '12px', bgcolor: tokens.surface,
            }}>
              <AppIcon name="chat" sx={{ color: tokens.muted, '& svg': { width: 16, height: 16 } }} />
              <InputBase
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="جست‌وجو در گفتگوها…"
                inputProps={{ 'aria-label': 'جست‌وجو در گفتگوها' }}
                sx={{ flex: 1, fontFamily: 'inherit', fontSize: 13, py: '9px' }}
              />
            </Box>

            <SubjectTabs
              subjects={chips}
              value={subjectFilter ?? 'همه'}
              onChange={(s) => setSubjectFilter(s === 'همه' ? null : s)}
            />
          </Box>

          <Box sx={{ flex: 1, overflowY: 'auto', px: '20px', pb: '24px' }}>
            {loading ? (
              <Box sx={{ display: 'grid', placeItems: 'center', py: '40px' }}>
                <CircularProgress size={22} sx={{ color: tokens.accent }} />
              </Box>
            ) : rows.length === 0 ? (
              <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12.5, py: '40px', lineHeight: 1.9 }}>
                {emptyHistoryMessage(query, subjectFilter)}
              </Typography>
            ) : rows.map((row) => (
              <Box
                key={row.id}
                sx={{
                  display: 'flex', alignItems: 'flex-start', gap: '10px', mb: '10px',
                  p: '12px', borderRadius: '14px', bgcolor: tokens.surface,
                  border: `1px solid ${row.id === activeSessionId ? tokens.tealDark : tokens.border}`,
                }}
              >
                <Box
                  component="button"
                  type="button"
                  onClick={() => {
                    const picked = sessions.find((x) => x.id === row.id)
                    if (picked) onPickSession(picked)
                  }}
                  sx={{
                    flex: 1, minWidth: 0, textAlign: 'start', border: 'none', p: 0,
                    bgcolor: 'transparent', cursor: 'pointer', fontFamily: 'inherit',
                    '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                  }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: '7px', mb: '5px' }}>
                    <Box component="span" sx={{
                      flex: 'none', px: '8px', py: '2px', borderRadius: '999px',
                      bgcolor: tokens.primaryLow, color: tokens.accentMuted,
                      fontSize: 10.5, fontWeight: 800,
                    }}>
                      {row.subject}
                    </Box>
                    <Typography component="span" sx={{
                      fontSize: 13, fontWeight: 800, color: tokens.fg,
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    }}>
                      {row.title}
                    </Typography>
                  </Box>
                  {row.preview && (
                    <Typography sx={{
                      fontSize: 11.5, color: tokens.muted, mb: '4px',
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                    }}>
                      {row.preview}
                    </Typography>
                  )}
                  <Typography sx={{ fontSize: 10.5, color: tokens.muted }}>
                    {row.when}{row.count ? `، ${toFa(row.count)} پیام` : ''}
                  </Typography>
                </Box>

                {confirmId === row.id ? (
                  <Box sx={{ display: 'flex', flexDirection: 'column', gap: '5px', flex: 'none' }}>
                    <Box
                      component="button" type="button"
                      onClick={() => void remove(row.id)}
                      sx={{
                        px: '9px', py: '5px', borderRadius: '9px', border: 'none',
                        bgcolor: tokens.error1, color: tokens.accentOn,
                        fontFamily: 'inherit', fontSize: 11, fontWeight: 800, cursor: 'pointer',
                        '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                      }}
                    >
                      حذف
                    </Box>
                    <Box
                      component="button" type="button"
                      onClick={() => setConfirmId(null)}
                      sx={{
                        px: '9px', py: '5px', borderRadius: '9px',
                        border: `1px solid ${tokens.border}`, bgcolor: 'transparent',
                        color: tokens.muted, fontFamily: 'inherit', fontSize: 11, cursor: 'pointer',
                        '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                      }}
                    >
                      انصراف
                    </Box>
                  </Box>
                ) : (
                  <Box
                    component="button" type="button"
                    aria-label={`حذف گفتگوی ${row.title}`}
                    onClick={() => setConfirmId(row.id)}
                    sx={{
                      flex: 'none', display: 'grid', placeItems: 'center',
                      // A quiet icon, not a boxed button: it asks before it
                      // deletes, so it needs no visual weight on every row.
                      width: 32, height: 32, borderRadius: '9px',
                      border: 'none', bgcolor: 'transparent',
                      color: tokens.faint, opacity: 0.7, cursor: 'pointer',
                      '&:hover': { opacity: 1 },
                      '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                    }}
                  >
                    <AppIcon name="trash" sx={{ '& svg': { width: 15, height: 15 } }} />
                  </Box>
                )}
              </Box>
            ))}
          </Box>
        </Box>
      )}
    </Drawer>
  )
}
